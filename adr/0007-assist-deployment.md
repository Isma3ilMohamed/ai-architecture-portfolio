# ADR-0007: Nabd Assist runs as separate services with an in-country model-serving node

```
Status:  Accepted
Session: 5 (service deployment)
Date:    2026-12-04
```

## Context

Session 4 designed Nabd Assist as one service with three parts inside: ingestion, the RAG module
and the lookups ([ADR-0006](0006-rag-chatbot.md)). Session 5 asks how it runs. Three facts shape
the answer.

- **The load is small, but it has a peak.** About 9,000 messages a day, 4,000 of them document
  questions. The evening peak is about 0.3 messages a second, and about 1 a second in Ramadan. We
  design for 1 a second. The index holds about 1,500 chunks.
- **Ingestion and questions behave differently.** At the start of each month about 150
  distributors update their terms. Scanned files go through Arabic OCR, which is heavy on CPU and
  memory. A retailer's question has a 6-second budget at p95.
- **Typed text is the riskiest data we handle.** Retailers type phone numbers and names into the
  chat. Under ADR-0005 the guard model is reached through `LLMClient`, so today the raw question
  would cross the border before anything scanned it.

The document count alone does not force a split. Three things do: OCR bursts must not eat the
query budget, the index and the queries must use one embedding model version, and a
cross-encoder re-ranker over 20 candidates takes seconds on CPU but about 100 ms on a GPU.

## Options

**A. One Assist deployable.** Ingestion, retrieval and lookups in one service. Embeddings and the
guard go through the API, and re-ranking runs on CPU.

**B. Split by workload, with an in-country model node.** Ingestion runs as an Airflow DAG on the
CPU workers Nabd already has. The RAG service is stateless. One in-country GPU node serves the
small models: embeddings, the re-ranker, and a small LLM for intent, query rewrite and both
guards. Generation stays at the API provider behind `LLMClient`.

**C. Everything in-country, generation included.** This is ADR-0001 option B: a larger
open-weight model on our own GPUs drafts the answers too.

## Trade-offs

| | p95 latency | PII exposure (P3) | Ops load | Monthly cost shape | Arabic quality |
| --- | --- | --- | --- | --- | --- |
| A | Over 6 s: CPU re-rank alone takes seconds | Raw question leaves the country before the guard sees it | Lowest: one service | Per token, grows with every message | Strong |
| B | About 4.7 s | Only de-identified text leaves, after an in-country scan | One GPU node, two serving runtimes | One node flat, plus per-token generation | Strong for answers; good enough for routing and guards |
| C | Close to B, if the GPUs are sized for generation | Nothing leaves | Highest: larger GPUs, model upgrades, dialect tuning | High flat floor | Weaker until fine-tuned |

## Decision

**Option B.** A misses the 6-second target and sends raw text abroad. C removes the last
vendor, but it brings back every cost ADR-0001 rejected, and Arabic answer quality is the part we
can least afford to lose. B keeps the strong model for the one step that needs it and brings
everything else that touches typed text inside the country.

The design and the numbers are in
[05-deployment-mini-project.md](../docs/05-deployment-mini-project.md) and the deployment view
[`05-assist-deployment.drawio`](../diagrams/src/05-assist-deployment.drawio).

## Consequences

- Platform owns one GPU node (24 GB, L4 class). It runs TEI for the embedding model and the
  re-ranker, and vLLM for the small LLM. vLLM is capped at 75% of the card and 4,096 tokens per
  request, so the KV cache holds about 50 requests at once.
- For Assist, the guard model from [ADR-0005](0005-guardrail-scanning.md) moves in-country. That
  is ADR-0005's own revisit trigger. Campaign drafts keep the guard as it is.
- Assist embeddings come from the in-country Embedding service and are costed per node, not per
  token ([ADR-0003](0003-vector-store.md)). The `VectorStore` decision is unchanged.
- `LLMClient` is the only component allowed to send anything out of the country. Its adapters are
  provider A and provider B, same model, under a DPA.
- Each failure has a degraded mode. If the Vector DB is down, a rule-matched FAQ answers. If the
  providers are down, an extractive answer with excerpts and titles is shown. If the model node is
  down, the retailer gets a rule menu, and nothing typed leaves the country unscanned.
- Ingestion gets a write role on the index. The RAG service is read-only there.

## Revisit when

- Fewer than 1,000 document questions a day after 3 months: drop the node and run an ONNX
  re-ranker on CPU.
- Generation moves in-country (the ADR-0001 trigger): add a second GPU node in the same cluster.

## Related

P1, P3, P4 · [ADR-0001](0001-llm-hosting.md) · [ADR-0003](0003-vector-store.md) ·
[ADR-0005](0005-guardrail-scanning.md) · [ADR-0006](0006-rag-chatbot.md)
