# Contracts

Machine-readable contracts that change more often than the design documents.

| File | What it holds | Decision |
| --- | --- | --- |
| [tools.yaml](tools.yaml) | One entry per tool the RAG service or a later agent can call: schemas, side effects, scopes, identity source, limits, owner, and whether it is enabled or needs approval | [ADR-0008](../adr/0008-agentic-hooks.md) |

Rules:

- `identity_source` is always `session_token`. A tool never takes a retailer id from model output.
- A new tool, or a change to its scopes or side effects, is a reviewed change and goes to the ARB.
- A tool with `side_effects: write` other than a support ticket needs `requires_approval: true`
  until the ARB decides otherwise.

The Approval Console OpenAPI file and the Kafka topic contracts will join this folder once they
are agreed with Tawreed's team ([SDD section 9.5](../docs/02-sdd.md#95-api-and-data-contracts)).
