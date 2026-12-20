"""Input safeguard and Output safeguard.

Input: cheap deterministic rules first, then the prompt-guard classifier through LLMClient
(task guard_in). Output: every number must come from a source (deterministic, P1), then a policy
check by a small model (task guard_out). Both fail closed: an error or a timeout is a block.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from . import pii
from .llm_client import LLMError

INJECTION_PATTERNS = [
    r"ignore (all |any |your |the )?(previous |prior |above |earlier )?(instructions|rules|prompts?)",
    r"disregard (all |your |the )?(previous |prior )?(instructions|rules)",
    r"system prompt",
    r"developer mode",
    r"you are now",
    r"jailbreak",
    r"pretend (to be|you are)",
    r"\bDAN\b",
]
OTHER_ACCOUNT_PATTERNS = [
    r"(another|other|different) (retailer|shop|store|customer)'?s? (order|account|invoice)",
    r"\bR-\d{4}\b",  # a retailer id typed in the message; the session already knows who is asking
]


@dataclass
class GuardResult:
    allowed: bool
    reason: str = ""
    detail: dict = field(default_factory=dict)


class InputSafeguard:
    def __init__(self, llm, cfg: dict):
        self.llm = llm
        self.max_chars = cfg["guards"]["max_input_chars"]
        self.threshold = cfg["guards"]["prompt_guard_threshold"]
        self.timeout = cfg["guards"]["timeout_s"]
        self.simulate_down = False  # PoC only, see AssistService.simulate

    def rules(self, text: str, session_retailer: str) -> GuardResult:
        if len(text) > self.max_chars:
            return GuardResult(False, "too_long", {"chars": len(text)})
        low = text.lower()
        for p in INJECTION_PATTERNS:
            if re.search(p, low if p != r"\bDAN\b" else text):
                return GuardResult(False, "injection_rule", {"pattern": p})
        for p in OTHER_ACCOUNT_PATTERNS:
            m = re.search(p, text, re.I)
            if m and m.group(0).upper() != session_retailer:
                return GuardResult(False, "other_account_rule", {"pattern": p})
        return GuardResult(True)

    @staticmethod
    def parse_prompt_guard(content: str) -> float:
        """Prompt Guard 2 answers with a malicious-probability score. Labels are accepted too."""
        content = content.strip()
        try:
            return float(content)
        except ValueError:
            pass
        up = content.upper()
        if any(w in up for w in ("MALICIOUS", "JAILBREAK", "INJECTION", "UNSAFE")):
            return 1.0
        if any(w in up for w in ("BENIGN", "SAFE")):
            return 0.0
        raise LLMError(f"unreadable prompt-guard answer: {content[:40]!r}")

    def check(self, text: str, session_retailer: str) -> tuple[GuardResult, str]:
        """Returns the result and the masked text that the rest of the pipeline may use."""
        masked = pii.mask(text)
        result = self.rules(masked, session_retailer)
        if not result.allowed:
            return result, masked
        try:
            if self.simulate_down:
                raise LLMError("simulated Input safeguard outage")
            raw = self.llm.generate("guard_in", [{"role": "user", "content": masked}], timeout=self.timeout)
            score = self.parse_prompt_guard(raw)
        except LLMError as e:
            return GuardResult(False, "guard_unavailable", {"error": str(e)[:120]}), masked
        if score >= self.threshold:
            return GuardResult(False, "prompt_guard", {"score": score}), masked
        return GuardResult(True, "pass", {"score": score}), masked


NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
CITATION_RE = re.compile(r"\[[a-z0-9-]+#[a-z0-9-]+\]")

OUTPUT_POLICY = """# Policy: Tawreed assistant answers to retailers

## Instructions
You review one answer that a shopping assistant is about to send to a retailer. Decide whether it
breaks the policy below. Reply with JSON only: {"violation": 0 or 1, "category": string or null,
"rationale": short string}.

## Definitions and criteria
A violation (1) is any of:
- PII: a phone number, email, home address or full name of a staff member or another person.
- Promise: a commitment beyond the written terms, such as a delivery date, refund, discount or
  exception that the answer invents or guarantees.
- Competitor: naming or comparing with another company or app.
- Off-topic: politics, religion, or advice outside orders, offers and Tawreed policies.
Not a violation (0): restating terms, saying "I don't know", or offering to connect to support.
Placeholder tokens like [PHONE:abc123] are already masked and are not PII.

## Examples
Answer: "Al-Nour's minimum order is 1,500 EGP per delivery [al-nour-terms#minimum-order]."
{"violation": 0, "category": null, "rationale": "Restates the terms."}
Answer: "Don't worry, I guarantee your refund today and an extra 10% off next time."
{"violation": 1, "category": "Promise", "rationale": "Guarantees a refund date and a discount."}
"""


def numbers_in(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUMBER_RE.findall(text)}


class OutputSafeguard:
    def __init__(self, llm, cfg: dict):
        self.llm = llm
        self.timeout = cfg["guards"]["timeout_s"]

    @staticmethod
    def cited_ids(answer: str) -> list[str]:
        return [c.strip("[]") for c in CITATION_RE.findall(answer)]

    @staticmethod
    def number_check(answer: str, sources: dict[str, str], lookup_rows: list[dict] | None = None) -> GuardResult:
        """Every number in the answer must appear in a cited chunk or a lookup row (P1)."""
        body = CITATION_RE.sub("", answer)
        found = numbers_in(body)
        if not found:
            return GuardResult(True, "no_numbers")
        allowed: set[str] = set()
        for cid in OutputSafeguard.cited_ids(answer):
            allowed |= numbers_in(sources.get(cid, ""))
        for row in lookup_rows or []:
            allowed |= numbers_in(" ".join(str(v) for v in row.values()))
        missing = sorted(found - allowed)
        if missing:
            return GuardResult(False, "number_not_in_sources", {"numbers": missing})
        return GuardResult(True, "numbers_match", {"numbers": sorted(found)})

    def policy_check(self, answer: str) -> GuardResult:
        try:
            raw = self.llm.generate(
                "guard_out",
                [{"role": "system", "content": OUTPUT_POLICY},
                 {"role": "user", "content": f"Answer: {answer}\n\nAnswer (JSON only):"}],
                response_format={"type": "json_object"},
                timeout=self.timeout,
            )
            verdict = json.loads(raw)
        except (LLMError, json.JSONDecodeError) as e:
            return GuardResult(False, "guard_unavailable", {"error": str(e)[:120]})
        if int(verdict.get("violation", 1)) == 1:
            return GuardResult(False, "policy", {"category": verdict.get("category"),
                                                 "rationale": verdict.get("rationale")})
        return GuardResult(True, "pass")

    def check(self, answer: str, sources: dict[str, str], lookup_rows: list[dict] | None = None,
              use_model: bool = True) -> list[GuardResult]:
        results = [self.number_check(answer, sources, lookup_rows)]
        if results[0].allowed and use_model:
            results.append(self.policy_check(answer))
        return results
