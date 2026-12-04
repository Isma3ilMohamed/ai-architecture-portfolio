# Session 5 mini project: Nabd Assist deployment and multi-turn context

**Ismail Mohamed · 2026-12-04** · Diagram:
[`05-assist-deployment.drawio`](../diagrams/src/05-assist-deployment.drawio) · Design:
[04-rag-chatbot.md](04-rag-chatbot.md) · [ADR-0007](../adr/0007-assist-deployment.md)

**Assumptions, to confirm with Tawreed.**
- ~20,000 active retailers; 15% use Assist daily, 3 messages each: ~9,000 messages, ~4,000 document questions.
- Evening peak (20:00-23:00) ~0.3 messages/s, ~1/s in Ramadan. We design for 1/s.
- ~1,500 chunks; ~150 distributors, with a burst of terms updates at the start of each month.

## 1. Deployment

- **Ingestion service:** the Airflow DAG `assist_ingest` on Nabd's existing CPU workers, reading
  only `clean/`: detect + parse, PII scrub, Chunking & metadata tagging, embed (batch lane), upsert.
- **RAG service (Assist):** 3 stateless pods, HPA on CPU. PII filters, Context builder, Retrieve +
  re-rank, Generate & check, Read-only lookup, History manager and Fallback rules are modules.
- **Model serving node:** one in-country 24 GB GPU (L4 class). Embedding service (BGE-M3 v1,
  pinned, TEI; `/v1/embed` returns model + version; a batch lane that pauses when queries queue).
  Re-ranker (bge-reranker-v2-m3, TEI). Small LLM (Qwen2.5-7B-Instruct AWQ, vLLM) for intent +
  query rewrite and both safeguards.
- **Stores:** Object storage (`raw/` restricted, `clean/`). Vector DB: pgvector, queries on the
  read replica. Chatbot DB: `assist_chat.conversations` and `turns`, masked text, 90 days.
- **LLM layer:** generation stays at an API behind `LLMClient` (2 pods, ADR-0001), the only
  component allowed to send anything abroad. Adapters: provider A, provider B (same model).

## 2. Four-perspective review

**Security** *(Information + Operational)*
- **Upstream, not only runtime.** Distributor files can carry staff phones and bank details.
  `pii_scrub` swaps them for keyed HMAC tokens (a plain hash of an 11-digit phone can be
  brute-forced). Ingestion cannot read `raw/`. Chat is still masked before any model call or DB
  write: retailers type phone numbers.
- **In-country.** The only egress is `LLMClient` to the two providers, de-identified, under a DPA
  (PDPL, Law 151/2020). Typed text is scanned in-country first, so the guard moved off the API.
- **Least privilege.** Ingestion writes to the index; the RAG service only reads it.

**Performance** *(Concurrency)*. The document count alone does not force the split. Three things
do: month-start OCR bursts must not eat the 6 s budget; index and queries must share one embedding
version; a cross-encoder over 20 candidates of ~450 tokens takes seconds on CPU, ~100 ms on GPU.

| One 24 GB card | Memory |
| --- | --- |
| TEI, 2 models + batch buffers | ~5 GB |
| vLLM: Qwen2.5-7B AWQ weights | 5.5 GB |
| vLLM: CUDA graphs, activations | 1.5 GB |
| vLLM: KV-cache pool | ~11 GB |

vLLM `gpu_memory_utilization` = 0.75 (18 GB). KV per token = 2 × 28 layers × 4 KV heads × 128 × 2
bytes = 56 KiB. At `max_model_len` 4,096 a request claims up to 224 MiB: ~50 fit, peak need ~10.
At the 32k default only 6 fit and Ramadan evenings would queue, so history is capped.

p95: routing 100 ms · PII filters 20 · Context builder in parallel with the Input safeguard 550 ·
embed + search 80 · re-rank 120 · generate 3,500 · Output safeguard 300 = **~4.7 s of 6 s**.

**Availability** *(Operational)*. Partial failure gives partial service.
- Vector DB: replica, then primary; both down, a rule-matched FAQ (40 approved answers) or "logged
  for support". Small talk, lookups and handoff keep running.
- Provider: `LLMClient` probes every 10 s; the breaker opens on 5 failures in a row, >20% errors
  in 1 min or p95 > 8 s, and switches to B (S1 alert). A half-open probe every 30 s restores A.
- Both providers: an extractive answer, top 3 excerpts with titles; numbers from the source (P1).
- Model node: a rule menu (orders, offers, support). Nothing typed leaves unscanned.

**Evolution** *(Functional)*. A new embedding model ships as `/v2` with a second index, then a
switch; campaign retrieval (ADR-0003) can follow. Services call `LLMClient.generate(task,
messages)`, never a vendor. `VectorStore` keeps Qdrant a one-component move.

## 3. Multi-turn context engineering

- **Hybrid history.** Last 6 turns verbatim. Past 6 turns or 1,500 tokens, older turns fold into a
  ≤250-token summary written after the reply. Distributor, governorate, product and order id live
  in `slots`. Most chats are 1-4 turns and never summarised; 30 idle minutes start a new one. A
  pure window forgets the distributor from turn 1; summarising from turn 1 distorts short chats.
- **Standalone query.** The Context builder turns summary + slots + last 3 turns + the new message
  into one search string; only that is embedded. "Does Al-Nour deliver to Tanta on Thursday?" then
  "and the minimum order?" becomes "minimum order, Al-Nour distributor, Tanta". Compound questions
  split into up to 3 sub-queries; 5 chunks kept, at least one per part.
- **Conflicts.** "No, I meant Mansoura" overwrites the slot. An unmarked switch gets "Al-Nour or
  Al-Hoda?", and re-ranking drops the other distributor. A changed order or date is a lookup
  parameter. Sources that still disagree are both shown, with support offered.

## 4. Session 4 feedback, closed

- **Scanned PDFs.** Under ~50 characters per page means scanned: Arabic OCR on the CPU workers.
  Pages under 0.85 confidence are not indexed; the file goes to ops review, the distributor is
  asked for the terms form, and the current version stays live.
- **Missed expiry webhook.** Every chunk carries `valid_until`, filtered in the same SQL as the
  search, so expired terms stop being served without any event. An hourly reconciliation DAG
  compares the doc registry (fed by CDC) with the index and fixes drift; drift that survives two
  runs alerts (S1). Events are idempotent on (doc_id, version), with a dead-letter queue.

## Bonus: Day 1 vs scale-up

| Deferred | Day 1 | Add it when |
| --- | --- | --- |
| Qdrant | pgvector + read replica | >5M vectors or p95 retrieval >200 ms (ADR-0003) |
| Second GPU node | One node + rule menu | 99.5% SLO missed twice because of the node, or peak KV-pool use >60% |
