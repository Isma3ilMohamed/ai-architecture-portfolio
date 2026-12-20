"""One JSONL trace line per message, with the fields from 06-security-and-evals.md section 4.

Stands in for Langfuse. Only masked text is written.
"""
from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from . import pii


STEP_NAMES = [
    ("input_safeguard", "Input safeguard"),
    ("context_builder", "Context builder"),
    ("lookup", "Read-only lookup"),
    ("retrieve_rerank", "Retrieve + re-rank"),
    ("generate", "LLMClient (answer)"),
    ("output_safeguard", "Output safeguard"),
    ("summary", "History manager"),
]


def _step_detail(key: str, t: dict) -> str:
    if key == "input_safeguard":
        g = t["guards"].get("input", {})
        if not g.get("allowed", True):
            return f"BLOCK ({g.get('reason')})"
        score = g.get("detail", {}).get("score")
        return f"pass (rules, prompt guard {score:.2f})" if score is not None else "pass"
    if key == "context_builder":
        return f"intent={t['intent']}  query=\"{t['rewritten_query']}\""
    if key == "lookup":
        return f"get_order_status, {'found' if t.get('lookup', {}).get('found') else 'not found'} -> template, no LLM"
    if key == "retrieve_rerank":
        if t.get("fallback_reason") == "vector_db_down":
            return "Vector DB down"
        top = ", ".join(f"{c['chunk_id']} {c['rerank']:.1f}" for c in t["chunks"][:3])
        return f"top: {top}" if top else "no candidates"
    if key == "generate":
        calls = [c for c in t["llm_calls"] if c["task"] == "answer"]
        ok = next((c for c in calls if c["ok"]), None)
        if ok:
            return f"{ok['model']}, {ok['tokens_in']}+{ok['tokens_out']} tokens"
        return f"failed, {len(calls)} tries"
    if key == "output_safeguard":
        return ", ".join(g["reason"] for g in t["guards"].get("output", []))
    return ""


def step_rows(t: dict) -> list[tuple[str, str, int]]:
    """(step, detail, ms) for each step a message went through. Used by the CLI and the UI."""
    ms = t["latency_ms"]
    return [(label, _step_detail(key, t), ms[key]) for key, label in STEP_NAMES
            if key in ms and not (key == "summary" and ms[key] < 5)]


class Trace:
    def __init__(self, conversation_id: str, retailer_id: str, query: str):
        self.started = time.perf_counter()
        self.data = {
            "trace_id": uuid.uuid4().hex[:12],
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "conversation_id": conversation_id,
            "retailer_id": retailer_id,
            "query": pii.mask(query),
            "rewritten_query": None,
            "intent": None,
            "route": None,
            "chunks": [],
            "answer": None,
            "guards": {},
            "handoff_reason": None,
            "latency_ms": {},
            "llm_calls": [],
        }

    @contextmanager
    def step(self, name: str):
        start = time.perf_counter()
        try:
            yield
        finally:
            ms = int((time.perf_counter() - start) * 1000)
            self.data["latency_ms"][name] = self.data["latency_ms"].get(name, 0) + ms

    def set(self, **fields) -> None:
        self.data.update(fields)

    def finish(self, answer: str, calls) -> dict:
        self.data["answer"] = pii.mask(answer)
        self.data["llm_calls"] = [asdict(c) for c in calls]
        self.data["tokens"] = {
            "in": sum(c.tokens_in for c in calls),
            "out": sum(c.tokens_out for c in calls),
        }
        self.data["cost_usd"] = round(sum(c.cost_usd for c in calls), 6)
        self.data["latency_ms"]["total"] = int((time.perf_counter() - self.started) * 1000)
        return self.data


class TraceWriter:
    def __init__(self, traces_dir: Path):
        self.dir = traces_dir
        self.dir.mkdir(parents=True, exist_ok=True)

    def write(self, record: dict) -> None:
        path = self.dir / f"{record['ts'][:10]}.jsonl"
        with path.open("a") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
