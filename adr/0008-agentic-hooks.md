# ADR-0008: Agentic-ready extension hooks

```
Status:  Accepted
Session: 6 (orchestration, evaluation and GPU capacity)
Date:    2026-12-13
```

## Context

Round 2 of the course adds an agent layer: a model that picks tools and runs several steps to
finish a task. Nabd has none of that yet, but three pieces already point the way.

- `LLMClient` is the only model gateway. Every call is tokenized, traced and costed there
  ([ADR-0001](0001-llm-hosting.md)).
- Assist's lookups are read-only, and they take the retailer id from the session token, never
  from model output ([ADR-0006](0006-rag-chatbot.md)).
- The Approval Console already gives campaigns a human approval step (P2).

If an agent arrives without agreed contracts, each tool will pick its own identity, scopes and
failure behaviour, and the guarantees above will be rebuilt or lost one tool at a time.

## Options

**A. Add nothing now.** Round 2 designs the agent layer from scratch.

**B. Adopt a full agent framework now.** Pick a framework and run Assist's routing through it
today.

**C. Thin contracts now, no agent shipped.** Write down how tools, roles, model calls, run state
and approvals will work, and wire the existing pieces to them. No agent code.

## Trade-offs

| | Work now | Risk to Round 1 | Cost of Round 2 | Lock-in |
| --- | --- | --- | --- | --- |
| A | None | None | High: identity, scopes and approval rebuilt per tool | None |
| B | High | High: a new runtime on the live chat path | Low | High: framework choices made before the use cases are known |
| C | Small: one file, one table, two interfaces | None: nothing new runs | Low: the agent plugs into four points | Low: the contracts are plain YAML and SQL |

## Decision

**Option C.** Four hooks:

1. **Tool contracts** in [`contracts/tools.yaml`](../contracts/tools.yaml). One entry per tool:
   name, version, description, input schema, output schema, `side_effects`, scopes,
   `identity_source` (always the session token), rate limit, timeout, owner and `enabled`. Round 1
   tools are `get_order_status`, `get_offer_price`, `search_policy` and `handoff_to_support`. The
   first three have no side effects. `handoff_to_support` creates a support ticket: the only
   write, scoped to the asking retailer, with no approval needed. One proposed write tool,
   `draft_reorder`, is listed with `enabled: false` and `requires_approval: true`.
2. **RBAC.** Roles: retailer, distributor, marketer, ops_reviewer, assist_service and
   agent_service. A tool runs with the scopes of the human in the session intersected with the
   service's scopes, never more (P3).
3. **LLM gateway.** `LLMClient.generate(task, messages, tools=None)`. Model routing and a token
   budget per task. Tool calls pass through it, so they are traced, scanned and costed.
4. **State and human approval.** An `agent_runs` table (run_id, conversation_id, step, state,
   status, updated_at), so a run resumes after a crash instead of repeating a step.
   `ApprovalHook.request(action, payload, approver_role, timeout)` returns approved, rejected or
   expired. It reuses the Approval Console, denies on timeout and writes to the audit log (P2).
   Any number a write tool proposes still comes from a lookup, never from the model (P1).

The prose version, with an example, is in [06-agentic-hooks.md](../docs/06-agentic-hooks.md).

## Consequences

- No agent code ships today. Round 2 plugs into these four points.
- A new tool is a reviewed change to `contracts/tools.yaml`, and it goes to the ARB like any new
  agent tool (governance pack, section 3).
- Assist's existing lookups are described as contracts now, so the RAG service and a later agent
  call them the same way.
- `LLMClient` gains a `tools` argument and a token budget per task. Callers that pass no tools see
  no change.

## Revisit when

The first write tool is enabled, or an agent needs more than 3 tool calls per request.

## Related

P1, P2, P3 · [ADR-0001](0001-llm-hosting.md) · [ADR-0005](0005-guardrail-scanning.md) ·
[ADR-0006](0006-rag-chatbot.md) · [ADR-0007](0007-assist-deployment.md)
