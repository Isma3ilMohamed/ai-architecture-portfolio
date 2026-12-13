# Agentic-ready hooks

**Session 6 · Ismail Mohamed · 2026-12-13** · Decision: [ADR-0008](../adr/0008-agentic-hooks.md) ·
Contracts: [`contracts/tools.yaml`](../contracts/tools.yaml)

Round 2 of the course adds an agent layer. Nabd ships no agent now. What it ships is four thin
contracts, so that when an agent arrives it plugs into rules that already hold today: one model
gateway, tools that take identity from the session, and a person who approves anything that
changes state at scale.

## 1. Tool contracts

Every tool the RAG service or a later agent can call is described in
[`contracts/tools.yaml`](../contracts/tools.yaml): name, version, what it does, input and output
schemas, side effects, scopes, where the caller's identity comes from, rate limit, timeout, owner
and whether it is enabled.

Round 1 has four tools. `get_order_status`, `get_offer_price` and `search_policy` only read.
`handoff_to_support` creates a support ticket. It is the only write, it is scoped to the asking
retailer, and it needs no approval, because a ticket only asks a person to look. One write tool is
proposed and switched off: `draft_reorder`, with `enabled: false` and `requires_approval: true`.

The identity rule is the same for all of them: `identity_source` is always the session token. A
tool never takes a retailer id from the model's output. That is what keeps "show me order 5531"
from reaching another retailer's order today, and it keeps holding when an agent picks the tool.

## 2. Roles

Six roles: retailer, distributor, marketer, ops_reviewer, assist_service and agent_service. A tool
runs with the scopes of the human in the session, intersected with the service's own scopes. An
agent acting for a retailer can never do more than that retailer could, and never more than the
agent service is allowed to do.

## 3. One model gateway

Every model call, tool calls included, goes through `LLMClient.generate(task, messages,
tools=None)`. Each task gets its own model route and token budget. Because tool calls pass through
the same gateway, they are traced in Langfuse, scanned by the safeguards and costed like any
other call. Callers that pass no tools see no change.

## 4. Run state and human approval

An agent run can stop halfway: a pod restarts, a provider times out. The `agent_runs` table keeps
run_id, conversation_id, step, state, status and updated_at, so a run resumes from its last step
instead of repeating one. That matters most for writes: a crash must not create two carts.

When a step needs a person, the agent calls `ApprovalHook.request(action, payload, approver_role,
timeout)`. It returns approved, rejected or expired. It reuses the Approval Console that already
approves campaigns (P2). A timeout is a denial, and every request and answer goes to the audit
log.

## Example: "reorder what I bought last week"

**Today.** Assist has no write tool for orders. The intent gate classifies the message as an
order action, which is out of scope for v1, so it routes to a handoff. `handoff_to_support`
opens a ticket with the transcript, and the retailer is told a person will follow up.

**In Round 2.** The agent calls `get_order_status` to find last week's order for the retailer in
the token. It then calls `draft_reorder`, which builds a draft cart from that order with today's
approved prices, taken from a lookup and never written by the model (P1). Because the tool has
`requires_approval: true`, the agent calls `ApprovalHook.request` with the retailer as the
approver. The retailer sees the draft cart and confirms or cancels. No answer within the timeout
means no cart. Each step is a row in `agent_runs`, so a restart after the draft does not build a
second one.

Enabling `draft_reorder` is the revisit trigger in ADR-0008: the first write tool goes back to the
ARB before it is switched on.
