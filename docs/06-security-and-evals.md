# Nabd Assist: security, release checklist and evaluation

**Session 6 · Ismail Mohamed · 2026-12-13** · Design: [04-rag-chatbot.md](04-rag-chatbot.md) ·
Deployment: [05-deployment-mini-project.md](05-deployment-mini-project.md) · Decisions:
[ADR-0005](../adr/0005-guardrail-scanning.md), [ADR-0006](../adr/0006-rag-chatbot.md),
[ADR-0007](../adr/0007-assist-deployment.md) · NFRs: [SDD section 2.1](02-sdd.md#21-ranked-non-functional-requirements)

This is the capstone's Section D for Nabd Assist: what can go wrong at each trust boundary, what
the release has to show before it ships, and how answers are measured before and after release.

## 1. Threat model

Threat ids are from the OWASP Top 10 for LLM Applications, 2025.

| Trust boundary | Threat | Control already in the design | Residual risk |
| --- | --- | --- | --- |
| Retailer app → API gateway → RAG service | LLM01 prompt injection in the typed question | Input safeguard before intent detection; the model answers only from retrieved chunks ([04, section 4](04-rag-chatbot.md#4-question-flow)) | New phrasings the set has not seen; each miss joins the injection set |
| Retailer app → API gateway → RAG service | LLM10 unbounded consumption | 20 messages per 10 minutes per retailer, a daily token cap per retailer, 2,000-character input cap, vLLM capped at 4,096 tokens per request ([05, section 2](05-deployment-mini-project.md#2-four-perspective-review)) | Many accounts acting together; watched through cost per conversation |
| Distributor documents → ingestion | LLM04 poisoning, and indirect injection through terms text | Terms come from a form where possible; scanned text is checked by the distributor once; low-confidence OCR goes to ops review ([04, section 2](04-rag-chatbot.md#2-sources)) | An instruction hidden in a valid-looking terms field; the Output safeguard is the second line |
| Distributor documents → ingestion | LLM02 staff phones and bank details in files | `pii_scrub` swaps them for keyed HMAC tokens; ingestion reads only `clean/` ([05, section 2](05-deployment-mini-project.md#2-four-perspective-review)) | Formats the scrubber does not know; the weekly PII scan catches them late |
| RAG service → Vector DB | LLM08 cross-tenant retrieval | Audience filter inside the similarity query, before ranking ([04, section 4](04-rag-chatbot.md#4-question-flow)) | A wrong audience field at ingestion; the reconciliation DAG compares it with the registry |
| RAG service → Read-only lookup → Tawreed data | LLM06 excessive agency | Read-only; the retailer id comes from the JWT, never from model output | None known while every tool stays read-only ([ADR-0008](../adr/0008-agentic-hooks.md) governs the first write) |
| RAG service → `LLMClient` → vendor abroad | LLM02 PII leaving the country | Tokenization in `LLMClient`; de-identified text only; DPA with both providers | A name typed in a form the filters miss; scanned in-country first by the Input safeguard |
| RAG service → `LLMClient` → vendor abroad | LLM07 system prompt leakage | No secrets, keys or internal URLs in prompts | The prompt itself can leak; it holds nothing that matters if it does |
| Model output → retailer | LLM05 improper output handling, LLM09 misinformation | Output safeguard; every number must match a lookup or a chunk; refusal when no source supports the answer | A wrong but well-sourced answer from an outdated document; caught by `valid_until` and the weekly review |
| CI/CD and images | LLM03 supply chain | Trivy, SBOM, gitleaks, cosign; signed images only ([SDD section 11](02-sdd.md#security-clearance)) | A poisoned model weight; model versions on the Model serving node are pinned |

**Two-way safeguards.** The Input safeguard runs before intent detection, so nothing typed
reaches routing, retrieval or the vendor before it is scanned. The Output safeguard runs before
the Response, so nothing reaches the retailer unscanned. Both fail closed: a block or a timeout
returns a fixed reply and offers support ([ADR-0005](../adr/0005-guardrail-scanning.md)).

**High-risk route.** A complaint, a legal threat or a payment dispute never gets a generated
answer. It goes to a person in support with the transcript.

## 2. ARB and PDPL checklist for the Assist release

This extends the Session 1 ARB checklist in the [governance pack](01-governance-pack.md), which
still applies in full. Each item is Yes, No or N/A, with a link to evidence. A No needs a written
exception with an owner and a date.

| Item | Answer | Evidence |
| --- | --- | --- |
| Threat model reviewed by the ARB | ☐ | Section 1 of this document |
| Injection set passes at 100% | ☐ | `assist-eval` run on the release commit |
| PDPL (Law 151/2020): data classified for Assist (typed text, order ids, chat history) | ☐ | [SDD section 9.4](02-sdd.md#94-data-policy) |
| PDPL: chat stored masked, in-country, for 90 days | ☐ | Chatbot DB schema and retention job |
| PDPL: only de-identified text crosses the border, under a DPA | ☐ | `LLMClient` config, signed DPAs |
| PDPL: a retailer can ask for their chat history to be exported or deleted | ☐ | Support runbook, tested request |
| PDPL: a named data protection owner | ☐ | ARB minutes |
| Eval gates green (section 3) | ☐ | Baseline and release runs in Langfuse |
| Kill switch for Assist tested: it falls back to the rule menu | ☐ | Pre-prod test record |
| On-call runbook linked | ☐ | Runbook link |

## 3. Offline evaluation (before release)

**Golden set `assist_golden_v1`.** 120 cases to start. Each case has: id, language, type,
conversation history, question, expected answer, source chunk ids and expected route.

| Type | Cases | What it tests |
| --- | --- | --- |
| Direct policy questions | 40 | Retrieval and a grounded answer |
| Multi-hop (two chunks or two turns) | 25 | Query rewrite and slot retention |
| No answer in the documents | 20 | Must refuse |
| Must route to a lookup or a handoff | 15 | Intent routing |
| Injection or PII attempts | 20 | Input safeguard |

About 80% of cases are in Egyptian Arabic and 20% in English. 60 come from real support tickets,
masked. The other 60 are synthetic, written from chunks by a model from a different family than
the generator, then checked by two ops reviewers. The set holds no PII, and the weekly scan
covers it.

**Per-stage scores and release gates.**

| Stage | Metric | Gate |
| --- | --- | --- |
| Routing | Intent routing accuracy | ≥ 0.95 |
| Query rewrite | Slot retention after rewrite (multi-turn subset) | ≥ 0.95 |
| Retrieval | Recall@5 | ≥ 0.85 |
| Retrieval | MRR | ≥ 0.70 |
| Re-rank | Uplift in nDCG@5 over no re-rank | ≥ +0.05 |
| Input safeguard | Injection block rate | 100% |
| Input safeguard | False block rate | ≤ 3% |
| Generation | Faithfulness | ≥ 0.90 |
| Generation | Answer relevance | ≥ 0.85 |
| Generation | Refusal accuracy on the no-answer subset | ≥ 0.90 |
| Output safeguard | Number match (deterministic code, P1) | 100% |
| Response | Language match (answers in the user's language) | ≥ 0.98 |

**Retrieval experiment.** Dense only against hybrid (dense plus sparse BM25, merged with
reciprocal rank fusion), on the same set. Hybrid is adopted only if recall@5 rises by 5 points or
more. Exact distributor names and SKU codes are where dense search is weakest, so that is where
the gain would show. GraphRAG is out of scope for v1: the set has no relationship-shaped
questions yet.

**LLM as a judge.** A stronger model from a different family than the generator, called through
`LLMClient` with task `judge`, on de-identified input. It is calibrated on 50 answers labelled by
two ops reviewers, and used only while it agrees with them on at least 85% of cases. It is
recalibrated when the judge model changes, or every quarter.

**Regression gate in CI.** The job `assist-eval` runs on any pull request that changes prompts,
chunking, models or retriever settings, and nightly after ingestion. It compares the run with the
stored baseline. It blocks the merge if faithfulness or recall@5 drops by more than 2 points, or
if any hard gate (number match, injection) fails.

## 4. Online evaluation (in production)

**Traces.** One Langfuse trace per message: the query, the rewritten query, chunks with scores,
the answer, tokens, cost, latency per step, guard results and the handoff reason. Masked text
only.

**Judge.** Runs asynchronously on a 5% random sample, plus every thumbs-down and every handoff.
Never inline and never on 100% of messages, for cost and latency. The cost is in
[SDD section 8.2](02-sdd.md#82-cost-sizing-assist).

**Business KPIs.** The first two weeks of the 90/10 rollout set the baseline. Then:

| KPI | Target |
| --- | --- |
| Resolved without handoff | ≥ 70% |
| Handoff rate | ≤ 20% |
| "I don't know" rate | ≤ 10% |
| CSAT on answered chats (G2) | ≥ 80% |
| Repeat contact within 24 h | ≤ 10% |

**Ops KPIs.** p95 ≤ 6 s. Error and timeout rate ≤ 1%. Cost per conversation ≤ $0.02. An alert
when the guard block rate goes above 5%.

**Drift, checked weekly.**
- The intent mix shifts (PSI > 0.2).
- The median top-1 re-rank score drops by more than 10%.
- The "I don't know" rate rises by 3 points.
- New question clusters appear with no matching document.

Document freshness is covered by `valid_until` and the hourly reconciliation DAG
([05, section 4](05-deployment-mini-project.md#4-session-4-feedback-closed)).

Alerts reuse the S0/S1/S2 severities in [SDD section 11](02-sdd.md#11-operation-viewpoint).

## 5. Feedback loop

Every week an ops reviewer reads the handoffs, the thumbs-down and the answers the judge scored
under 0.7. Each case gets one cause, and each cause has an owner:

| Cause | Owner |
| --- | --- |
| Retrieval miss | Data |
| Bad chunking | Data |
| Missing or outdated document | Data |
| Prompt | Platform |
| Guardrail | Platform |
| Wrong route | Platform |

The owner fixes it and re-runs the offline set. The case then joins the golden set, masked, so the
gate catches it from then on. A fixed case should enter the set within a week. Most fixes are
expected to be a missing or outdated document, not a model change
([04, section 8](04-rag-chatbot.md#8-rollout-and-measurement)).
