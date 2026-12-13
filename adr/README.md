# ADRs

One file per architecture decision, named `NNNN-short-title.md`. Numbering is global across the
course, not per session. Each record opens with a `Status` / `Session` / `Date` block and cites
the principles (P1–P4) it serves; `tools/arch_lint.py` checks both in CI. An accepted ADR is
not rewritten: later changes go in an `## Amendments` section or a new ADR.

| ADR | Decision | Status |
| --- | --- | --- |
| [0001](0001-llm-hosting.md) | LLM hosting | Accepted, amended in Sessions 2 and 3 |
| [0002](0002-nba-batch-vs-realtime.md) | Next-best-action: batch vs real-time | Accepted |
| [0003](0003-vector-store.md) | Vector store | Accepted, amended by 0004 and in Session 5 |
| [0004](0004-own-analytical-store.md) | Own analytical store, fed by CDC | Accepted |
| [0005](0005-guardrail-scanning.md) | Guardrail scanning around every LLM call | Accepted, amended in Session 5 |
| [0006](0006-rag-chatbot.md) | Retailer questions answered by RAG | Accepted |
| [0007](0007-assist-deployment.md) | Assist deployment with an in-country model-serving node | Accepted |
| [0008](0008-agentic-hooks.md) | Agentic-ready extension hooks | Accepted |
