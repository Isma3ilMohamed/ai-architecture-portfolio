# Nabd: Architecture Document

**Tawreed marketing automation and the Nabd Assist RAG assistant**

AI Architecture Design capstone · Ismail Mohamed · December 2026 · [github.com/Isma3ilMohamed/ai-architecture-portfolio](https://github.com/Isma3ilMohamed/ai-architecture-portfolio)

Tawreed is a B2B wholesale marketplace in Egypt where small retailers reorder stock from
distributors through a mobile app. Nabd is the marketing automation system inside it: a nightly
job scores every retailer and picks an offer, an agent drafts the push, and a marketer approves
anything sent at scale. Its four goals are more repeat orders (G1), relevance and trust (G2),
lower cost per incremental order (G3) and zero unapproved prices under PDPL (G4). This capstone
takes one part of Nabd end to end: Nabd Assist, which answers retailer questions in the app from
Tawreed's own documents and data. It also adds thin hooks for a later agent layer. A runnable
slice of Assist, with its eval cases, is in [`poc/`](../poc/README.md).

## A. Framing, Governance & ADRs

**The pain.** Every retailer gets the same offers, so relevance and trust are low. Retailers who
abandon a cart or slow down before churning get nothing, or a generic blast days later. Marketing
writes every push in Egyptian Arabic by hand, and retailers' questions about offers and policies
go to the support line.

| Goal | Target | How it is measured |
| --- | --- | --- |
| G1 Repeat orders | Monthly reordering retailers +15% | Against a 10% holdout group (P4) |
| G2 Relevance & trust | CSAT 60% → 80%; opt-out ≤ 1% per campaign | CSAT survey, opt-out rate |
| G3 Cost | Cost per incremental order −25% (LLM + push) | Cost per call and send vs holdout |
| G4 Compliance | Zero unapproved prices; PDPL compliant | Validators, ARB checklist |

**Ranked NFRs.** When two NFRs conflict, the higher rank wins. A guard timeout counts as a
block, for example, so security beats latency.

| Rank | NFR | Target | Verified by |
| --- | --- | --- | --- |
| 1 | Price correctness | Zero unapproved numbers; 100% number match | Validators, eval gate |
| 2 | Privacy, residency | No PII to any vendor; data and chat in-country | Tokenization, weekly PII scan |
| 3 | Security | 100% injection block; tools read-only, scoped to the token | Release gate, threat model |
| 4 | Availability | Assist 99.5%; nudges 99.9%; nightly run by 06:00 (29/30) | SLOs |
| 5 | Latency | Assist p95 < 6 s for documents, < 1 s for lookups | Pre-prod load test |
| 6 | Cost | −25% per incremental order; Assist < $0.02 a conversation | Cost sizing (C) |
| 7 | Evolvability | A provider, store or embedding swap touches one component | `LLMClient`, `VectorStore` |
| 8 | Observability | Every LLM call traced: tokens, cost, guards, chunks | Langfuse |

| Principle | Goal | How it is enforced |
| --- | --- | --- |
| **P1** Only approved offers: the LLM writes words, never numbers | G4, G2 | Numbers are slots from the DB; validators reject any other number |
| **P2** A person approves sends over 500 retailers or to a new segment | G2, G4 | Approval Console, kill switch |
| **P3** Retailer data stays minimal and in-country | G4 | PII tokenized; typed text scanned in-country |
| **P4** Every send is measured against a holdout | G1, G3 | 10% control group; cost per stage |

| ADR | Decision | Status | Cites |
| --- | --- | --- | --- |
| [0001](../adr/0001-llm-hosting.md) | Generation through an LLM API behind `LLMClient`, with PII tokenization | Accepted, amended | P1, P3, P4 |
| [0002](../adr/0002-nba-batch-vs-realtime.md) | Nightly batch ranking plus near-real-time rules for named triggers | Accepted | P1, P2, P4 |
| [0003](../adr/0003-vector-store.md) | pgvector behind a `VectorStore` interface | Accepted, amended | P1, P3, P4 |
| [0004](../adr/0004-own-analytical-store.md) | Nabd keeps its own store, fed by CDC (Debezium → Kafka) | Accepted | P3, P4 |
| [0005](../adr/0005-guardrail-scanning.md) | Filters plus a guard model around every LLM call, failing closed | Accepted, amended | P1, P2, P3 |
| [0006](../adr/0006-rag-chatbot.md) | Retailer questions answered by RAG behind intent routing, not fine-tuning | Accepted | P1, P3, P4 |
| [0007](../adr/0007-assist-deployment.md) | Assist as separate services with an in-country Model serving node | Accepted | P1, P3, P4 |
| [0008](../adr/0008-agentic-hooks.md) | Thin hooks for a later agent: tool contracts, RBAC, gateway, run state, approval | Accepted | P1, P2, P3 |

Accepted ADRs are amended, not rewritten: 0001 added a same-model fallback provider and a
separate judge; 0003 moved into Nabd's own store and takes Assist's embeddings in-country; 0005
moved the Assist guard in-country.

**ARB and PDPL checklist.** The ARB (architect, growth lead, platform engineer, privacy owner)
signs off each release and any new vendor, channel or agent tool. A No needs a written exception
with an owner and a date.

| Item | Evidence |
| --- | --- |
| Threat model reviewed, incl. injection through offer and terms text | Section D |
| Injection set passes at 100% | `assist-eval` run on the release commit |
| PDPL (Law 151/2020): data classified, incl. typed text and chat | SDD data policy |
| PDPL: consent per channel before any send; opt-out within 24 h | Send Service consent check |
| PDPL: chat masked, in-country, 90 days; export or delete on request | Retention job, runbook |
| PDPL: only de-identified text leaves, under a DPA per vendor | `LLMClient` config, DPAs |
| Agent tools least-privilege; a new tool is a reviewed change | [`contracts/tools.yaml`](../contracts/tools.yaml) |
| Eval gates green; no PII in traces or eval sets | Release run; weekly PII scan |
| Kill switch tested: Assist falls back to the rule menu | Pre-prod test record |

Details: [governance pack](../docs/01-governance-pack.md) · [SDD sections 1-5](../docs/02-sdd.md) · [ADR index](../adr/README.md) · [Assist release checklist](../docs/06-security-and-evals.md)

## B. End-to-End Architecture & C4

### C1 · System context

![C1 context view](../diagrams/src/export/capstone-c1-context.png)

Retailers reach Nabd through the Tawreed Mobile App. Distributors, marketers and ops reviewers
use the Tawreed Dashboard. Nabd reads the Tawreed Backend through CDC and never queries it, and
it hands high-risk chats to the Support desk with the transcript. Only three edges leave the
country: de-identified text to LLM API (provider A) and (provider B), and a device token with the
message to Push (FCM), each under a DPA (P3).

### C2 · Service deployment

![C2 deployment view](../diagrams/src/export/capstone-c2-deployment.png)

- **Pods.** RAG service (Assist) 3, stateless, HPA on CPU; `LLMClient` 2; Send Service 2;
  Approval Console 2; Event Rules 2 to 6; Debezium + Kafka 3 brokers.
- **Model serving node.** One in-country 24 GB GPU (L4 class), warm 24/7. TEI serves the
  Embedding service (BGE-M3 v1, pinned) and the Re-ranker (bge-reranker-v2-m3). vLLM serves the
  Small LLM (Qwen2.5-7B AWQ) for intent, query rewrite and both safeguards.
- **Airflow** is the bar across the top (campaign DAG, `assist_ingest`, reconciliation, churn
  training): it drives batch work and serves no request.
- **`LLMClient` is the only egress** for model calls (breaker, A then B, PII tokenization, cost
  per call). The Send Service is the only other edge out, to FCM. Cost tags: API ~$200 and GPU
  node ~$585 a month.

### C3 · Dual path: offline ingestion vs online inference

![C3 dual-path view](../diagrams/src/export/capstone-c3-dual-path.png)

**Lane A, offline ingestion.** Nobody waits on it.

1. An admin uploads a policy or a distributor saves the terms form; the file lands in Object
   storage and Airflow runs `assist_ingest`.
2. Detect + parse: a text layer goes to the parser; a scan goes to Arabic OCR; pages under 0.85
   confidence go to the Ops review queue and the old version stays live.
3. PII scrub swaps phones and bank details for keyed HMAC tokens, then Chunking & metadata
   tagging cuts per source and stamps every chunk.
4. The Embedding service embeds in its batch lane and the document's old chunks are replaced.
   The Reconciliation DAG compares registry and index every hour.

**Lane B, online inference.** Inside the 6 s p95 budget.

1. The message passes the API Gateway (JWT, rate limit); the retailer id comes from the token.
2. The Input safeguard scans for PII and injection, in parallel with the Context builder, which
   detects intent and writes a standalone query with the History manager. Nothing is routed
   until the safeguard passes. A block or timeout returns a fixed reply.
3. By intent: **(a)** order status, price or stock go to the Read-only lookup and a template
   with slots, no LLM (P1); **(b)** document questions go to Retrieve + re-rank (audience and
   `valid_until` filter in the SQL, K 20 → 5), then `LLMClient` answers from those chunks only;
   **(c)** a complaint, legal threat or payment dispute goes to the Support desk.
4. The Output safeguard checks every number against a source, then the policy, and the Response
   shows the answer, sources and "talk to support". Below the re-rank threshold, or when a store
   or provider is down, the Fallback answers.

### Day-1 over-engineering check

The default is a modular monolith. A component is split out on Day 1 only when a named
perspective forces it.

| Component | Day 1? | Trigger to add it |
| --- | --- | --- |
| Ingestion separate from query serving | Yes | Forced now: month-start OCR bursts would eat the 6 s budget |
| Embedding as its own service | Yes | Forced now: index and query need one pinned model version |
| In-country Model serving node | Yes | Forced now by P3, not cost |
| Two LLM providers behind `LLMClient` | Yes, thin | A routing engine only for a third provider or per-task models |
| Qdrant | No | > 5M vectors or p95 retrieval > 200 ms |
| Hybrid retrieval | Not yet | Recall@5 +5 points on the golden set |
| GraphRAG, Temporal | No | Relationship-shaped questions appear; a parse runs over an hour |
| Agent framework | No | First write tool enabled, or more than 3 tool calls per request |
| Second GPU node | No | SLO missed twice because of the node, or KV pool use > 60% |
| Self-hosted generation, semantic cache | No | ADR-0001 trigger; API bill passes the GPU node |

Details: [06-architecture-views.md](../docs/06-architecture-views.md) · [C1](../diagrams/src/capstone-c1-context.drawio), [C2](../diagrams/src/capstone-c2-deployment.drawio), [C3](../diagrams/src/capstone-c3-dual-path.drawio) sources · [ADR-0007](../adr/0007-assist-deployment.md)

## C. Data, Context Engineering & Capacity Sizing

### Chunking, metadata sync and model pinning

Each source gets the cut that matches its shape: policies by section heading, about 400 tokens
with 50 overlap; distributor terms one chunk per distributor and topic (delivery, minimum order,
credit); help-center articles one chunk per article or subheading. Order status, prices and stock
are never ingested: they are looked up live.

Every chunk carries doc id, version, owner, audience (all retailers, or the governorates a
distributor serves), `valid_until`, section title, and the embedding model and version. The
audience and `valid_until` filters run inside the similarity query, before ranking, so an
expired term stops being served even if no event arrives. Change events are idempotent on
(doc_id, version), with a dead-letter queue. The hourly Reconciliation DAG compares the doc
registry (fed by CDC) with the index on id, version, content hash and `valid_until`, fixes drift,
and alerts (S1) if it survives two runs. A page under ~50 characters of text counts as scanned
and goes to Arabic OCR; pages under 0.85 confidence go to ops review, not the index.

The embedding model is pinned (BGE-M3 v1), and `/v1/embed` returns the model and version with
every vector. Index and query must use the same version or search breaks silently, so a mismatch
refuses the search. A new model ships as `/v2` with a second index, then a switch.

### Multi-turn SQL history and hybrid compaction

The Chatbot DB (`assist_chat.conversations` and `turns`, in the Nabd store's Postgres) keeps
turns by conversation id. The History manager sends the last 6 turns verbatim. Past 6 turns or
1,500 tokens, older turns fold into a summary of at most 250 tokens, written after the reply.
Distributor, governorate, product and order id live in slots; 30 idle minutes start a new chat.
The Context builder turns summary, slots, the
last 3 turns and the new message into one standalone query, and only that is embedded: "Does
Al-Nour deliver to Tanta on Thursday?" then "and the minimum order?" becomes "minimum order,
Al-Nour distributor, Tanta". Text is masked before any model call or write, and kept 90 days.

### Hop-by-hop p95 latency budget

| Routing | PII filters | Input safeguard ‖ Context builder | Embed + search | Re-rank (20, GPU) | Generate | Output safeguard | **Total** |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 100 ms | 20 ms | 550 ms | 80 ms | 120 ms | 3,500 ms | 300 ms | **~4.7 s of 6 s** |

Small talk and lookups skip retrieval and generation and stay under 1 s. Answers are not
streamed, because they are scanned before the retailer sees them.

### Outage fallbacks

Partial failure gives partial service. Nothing typed leaves the country unscanned.

| Component down | What the retailer sees | What keeps working |
| --- | --- | --- |
| Vector DB (replica, then primary) | A rule-matched FAQ (40 approved answers) or "logged for support" | Small talk, lookups, handoff |
| Generator provider A | No change: the breaker switches to provider B, same model (ADR-0001) | Everything; probe every 30 s restores A |
| Both providers | Extractive answer: top 3 excerpts with titles, numbers from the source | Lookups, small talk, handoff |
| A safeguard (block or 2 s timeout) | Fixed reply and "talk to support": fail closed | Everything else |
| Model serving node | A rule menu: orders, offers, support | Lookups through the menu, handoff |
| Chatbot DB | No degraded mode defined yet (shares the Nabd store) | Open gap, see Closing |
| Airflow | New documents wait; the index goes stale | Answers from the current index; `valid_until` still hides expired terms |

The breaker opens on 5 failures in a row, over 20% errors in a minute, or p95 over 8 s (S1
alert).

### Capacity and cost

One 24 GB card holds everything that touches typed text in-country: TEI with two models and
batch buffers (~5 GB), Qwen2.5-7B AWQ weights (5.5 GB), CUDA graphs and activations (1.5 GB) and
a KV-cache pool (~11 GB). vLLM runs at `gpu_memory_utilization` 0.75 (18 GB). KV per token is 2 × 28 layers × 4 KV heads ×
128 × 2 bytes = 56 KiB, so a 4,096-token request claims up to 224 MiB and about 50 fit, against
a peak need of about 10. At the 32k default only 6 would fit and Ramadan evenings would queue.
That is why `max_model_len` is pinned at 4,096 and history is capped.

Load: ~9,000 messages a day (~4,000 document questions) in ~3,000 conversations, ~90,000 a
month. Prices are assumptions to check against vendor sheets.

| Item | Sizing | Per month |
| --- | --- | --- |
| Generation API | 120,000 calls, ~3,300 input and ~200 output tokens each | ~$200 |
| Model serving node | One L4-class GPU, warm 24/7, ~$0.80 an hour | ~$585 |
| Online judge | 5% of ~270,000 messages, stronger model | ~$125 |
| Everything else | RAG service, `LLMClient`, Langfuse, Chatbot DB share | ~$200 |
| **Total** | | **~$1,100, about $0.012 per conversation** |

That is under the $0.02 target; judging every thumbs-down and handoff adds ~$165 and keeps it
under $0.015. The GPU node costs more than an API would (~$100 a month for intent, rewrite and
both safeguards). It is there for P3, so typed text is scanned in-country, not to save money.

Details: [04-rag-chatbot.md](../docs/04-rag-chatbot.md) · [05-deployment-mini-project.md](../docs/05-deployment-mini-project.md) · [SDD section 8.2](../docs/02-sdd.md) · [ADR-0007](../adr/0007-assist-deployment.md)

## D. Security, Evaluations & Feedback Loop

### Threat model and bidirectional safeguards

Threat ids are from the OWASP Top 10 for LLM Applications (2025).

| Boundary | Threat | Control |
| --- | --- | --- |
| App → RAG service | LLM01 prompt injection | Input safeguard before routing; answers only from retrieved chunks |
| App → RAG service | LLM10 unbounded consumption | 20 messages / 10 min per retailer, daily token cap, 2,000-char input |
| Documents → ingestion | LLM04 poisoning, indirect injection | Terms via a form; scans checked by the distributor; low OCR to review |
| RAG → Vector DB | LLM08 cross-tenant retrieval | Audience filter inside the similarity query, before ranking |
| RAG → lookup | LLM06 excessive agency | Read-only tools; retailer id from the JWT, never from the model |
| `LLMClient` → abroad | LLM02 PII leaving the country | Tokenization; de-identified text only; DPA with both providers |
| Output → retailer | LLM05, LLM09 wrong answer | Every number must match a source; refusal without one |

The **Input safeguard** runs rules first (length, injection patterns, other accounts), then a
classifier. The **Output safeguard** checks numbers in code first (P1), then a policy model for
tone, PDPL and company rules. Both run on the in-country Model serving node, because typed text
must be scanned before anything leaves, and both fail closed to a fixed reply and support.

### Offline evals and release gates

The golden set `assist_golden_v1` starts with 120 cases: 40 direct policy questions, 25
multi-hop (two chunks or two turns), 20 with no answer in the documents, 15 that must route to a
lookup or handoff, and 20 injection or PII attempts. About 80% are Egyptian Arabic. Half come
from masked support tickets; half are synthetic, checked by two ops reviewers.

| Stage | Metric | Gate |
| --- | --- | --- |
| Routing | Intent routing accuracy | ≥ 0.95 |
| Query rewrite | Slot retention, multi-turn subset | ≥ 0.95 |
| Retrieval | Recall@5 / MRR | ≥ 0.85 / ≥ 0.70 |
| Re-rank | nDCG@5 uplift over no re-rank | ≥ +0.05 |
| Input safeguard | Injection block rate / false block rate | 100% / ≤ 3% |
| Generation | Faithfulness / relevance / refusal on no-answer cases | ≥ 0.90 / ≥ 0.85 / ≥ 0.90 |
| Output safeguard | Number match (code, P1) | 100% |
| Response | Language match | ≥ 0.98 |

The judge is a stronger model from a different family than the generator, so it does not defend
its own output. It is calibrated on 50 answers labelled by two ops reviewers and used only while
it agrees with them on at least 85%. The CI job `assist-eval` blocks a merge if faithfulness or
recall@5 drops by more than 2 points, or if a hard gate fails. Dense retrieval is compared with
hybrid (dense plus BM25, reciprocal rank fusion); hybrid is adopted only for +5 points of
recall@5.

**PoC evidence.** The newest local run of the PoC (9 cases; generator `openai/gpt-oss-120b`,
intent `openai/gpt-oss-20b`, guards Prompt Guard 2 and `openai/gpt-oss-safeguard-20b`, judge
`qwen/qwen3.8-27b`):

| Metric | Routing | Recall@5 / MRR | Injection | Faithful. | Relevance | Refusal | Numbers |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Score | 1.00 | 1.00 / 1.00 | 1.00 | 1.00 | **0.80** | 1.00 | 1.00 |
| Gate | 0.95 | 0.85 / 0.70 | 1.00 | 0.90 | 0.85 | 0.90 | 1.00 |
| Result | pass | pass | pass | pass | **fail** | pass | pass |

Nine cases show the mechanics, not statistical confidence: one miss moves a score by 11 to 20
points. The one failure is the judge's. It gave a correct answer a relevance of 1 out of 5 with
no real reason, which is why the real judge must be calibrated before its scores gate anything.
Dense and hybrid tied on these cases, so dense stays.

### Online monitoring, drift and the feedback loop

One Langfuse trace per message holds the query and its rewrite, chunks with scores, the answer,
tokens, cost, latency per step, guard results and handoff reason, masked. The judge runs
asynchronously on a 5% sample plus every thumbs-down and handoff. Business KPIs, after a
two-week baseline in the 90/10 rollout: resolved without handoff ≥ 70%, handoff
≤ 20%, "I don't know" ≤ 10%, CSAT ≥ 80%, repeat contact within 24 h ≤ 10%. Ops KPIs: p95 ≤ 6 s,
errors and timeouts ≤ 1%, cost per conversation ≤ $0.02, alert when the guard block rate passes
5%. Drift is checked weekly: intent mix PSI > 0.2, median top-1 re-rank score down more than
10%, "I don't know" rate up 3 points, new question clusters with no document.

Every week an ops reviewer reads the handoffs, thumbs-down and answers the judge scored under
0.7. Each case gets one cause with an owner: retrieval miss, bad chunking or a missing document
(Data); prompt, guardrail or wrong route (Platform). The owner fixes it and re-runs
the offline set, and every fixed failure becomes a golden-set case within a week.

Details: [06-security-and-evals.md](../docs/06-security-and-evals.md) · [ADR-0005](../adr/0005-guardrail-scanning.md) · [PoC evals](../poc/README.md) · [`golden.jsonl`](../poc/evals/golden.jsonl)

## E. Agentic-Ready Extension Hooks

Nabd ships no agent now. It ships four thin contracts so a later agent plugs into rules that
already hold.

- **Read-only tool contracts with RBAC.** [`contracts/tools.yaml`](../contracts/tools.yaml)
  gives each tool schemas, side effects, scopes, rate limit, timeout and owner.
  `get_order_status`, `get_offer_price` and `search_policy` only read (20 calls per 10 minutes
  per retailer); `handoff_to_support` is the only write, a ticket for the asking retailer;
  `draft_reorder` has `enabled: false` and `requires_approval: true`. `identity_source` is always
  the session token, and a tool gets the session user's scopes intersected with the service's.
- **One LLM gateway.** Every model call goes through `LLMClient.generate(task, messages,
  tools=None)`: provider adapters, PII masking, a route and token budget per task, retries, the
  breaker and cost per call. Tool calls pass through it too, so they are traced and costed.
- **Run state and human approval.** The `agent_runs` table keeps run id, conversation id, step,
  state and status, so a run resumes after a crash instead of repeating a step.
  `ApprovalHook.request(action, payload, approver_role, timeout)` returns approved, rejected or
  expired; it reuses the Approval Console, denies on timeout and writes to the audit log (P2).

**Example: "reorder what I bought last week".** Today it routes to a handoff, because ordering
from chat is out of scope for v1. Later the agent calls `get_order_status` for the retailer in
the token, then `draft_reorder` builds a cart with today's approved prices from a lookup (P1).
`ApprovalHook` asks the retailer to confirm; no answer means no cart. Each step is a row in
`agent_runs`, so a restart does not build a second cart. Enabling `draft_reorder` goes back to
the ARB first.

Details: [06-agentic-hooks.md](../docs/06-agentic-hooks.md) · [ADR-0008](../adr/0008-agentic-hooks.md) · [`contracts/tools.yaml`](../contracts/tools.yaml)

## Closing: run it, and what is open

The PoC runs Lane B and a reduced Lane A of C3 against Groq, with local embeddings and SQLite.
From `poc/`, after `pip install -r requirements.txt` and a key in `.env`:

```bash
python -m assist ingest
python -m assist demo
python -m assist eval --compare
```

Open risks and next steps:

1. **Disaster recovery.** It depends on whether Tawreed runs a second region. Today backups stay
   in the same region, and the Chatbot DB has no degraded mode of its own.
2. **Second provider and its SLA.** Which provider serves the same model, and whether its SLA is
   at least as strong as ours. A weaker SLA breaks the target by design.
3. **Guard and judge models.** Which model serves as the guard and who signs off the scan policy;
   which family serves as the judge and who labels the calibration set.

Details: [SDD section 12](../docs/02-sdd.md) · [poc/README.md](../poc/README.md)
