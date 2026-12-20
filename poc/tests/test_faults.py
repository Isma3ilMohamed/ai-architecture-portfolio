"""The three failure switches, with the fake adapter."""
import json
import sqlite3

import pytest

from assist.llm_client import FaultAdapter, LLMClient
from assist.rag import BLOCKED_IN, SMALL_TALK

ANSWER = "Al-Nour's minimum order is 1,500 EGP per delivery [al-nour-terms#minimum-order]."


def route(messages):
    """A tiny router: enough to send each test message down its own path."""
    msg = messages[0]["content"].rsplit("New message: ", 1)[1]
    name = "lookup" if "O-" in msg else "small_talk" if msg.startswith("Hi") else "policy"
    return json.dumps({"intent": name, "standalone_query": "minimum order Al-Nour", "order_id": None})


@pytest.fixture
def chat(make_service):
    """chat(*faults) -> (service, adapter, ask)."""

    def _chat(*faults):
        svc, adapter = make_service({"intent": route, "answer": ANSWER})
        svc.llm._sleep = lambda s: None
        svc.simulate(faults)
        session = svc.new_session("R-1001")
        return svc, adapter, lambda text: svc.handle(session, text)

    return _chat


def failed_calls(reply):
    return sum(1 for c in reply.trace["llm_calls"] if c["task"] == "answer" and not c["ok"])


def test_no_fault_by_default(chat):
    svc, _, ask = chat()
    reply = ask("What is the minimum order?")
    assert svc.faults == [] and reply.route == "policy"
    assert reply.trace["simulated_faults"] == [] and reply.trace["breaker"] == "closed"


def test_retrieval_down_falls_back_and_keeps_lookups(chat):
    _, adapter, ask = chat("retrieval-down")
    reply = ask("What is the minimum order?")
    assert reply.route == "fallback" and reply.trace["fallback_reason"] == "vector_db_down"
    assert "How to track your order" in reply.text
    assert "answer" not in adapter.tasks_called()
    assert ask("Where is my order O-5531?").text.startswith("Order O-5531 is out for delivery")
    assert ask("Hi there").text == SMALL_TALK


def test_a_real_vector_db_error_takes_the_same_path(chat, monkeypatch):
    svc, _, ask = chat()

    def broken(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(svc.vdb, "search", broken)
    assert ask("What is the minimum order?").trace["fallback_reason"] == "vector_db_down"


def test_provider_down_opens_the_breaker_and_stops_calling(chat):
    svc, adapter, ask = chat("provider-down")
    first, second, third = (ask("What is the minimum order?") for _ in range(3))
    # 3 tries, then 2 more: the 5th failure opens it, even though guard and intent calls succeed between.
    assert [failed_calls(r) for r in (first, second, third)] == [3, 2, 0]
    assert [r.trace["breaker"] for r in (first, second, third)] == ["closed", "open", "open"]
    assert [r.route for r in (first, second, third)] == ["fallback"] * 3
    assert third.trace["fallback_reason"] == "provider_circuit_open"
    assert "answer" not in adapter.tasks_called()
    assert ask("Where is my order O-5531?").route == "lookup"


def test_breaker_goes_half_open_then_closes_on_a_good_probe(chat):
    svc, _, ask = chat("provider-down")
    now = [0.0]
    svc.llm.provider._clock = lambda: now[0]
    ask("What is the minimum order?"), ask("What is the minimum order?")
    assert svc.llm.breaker_state == "open"
    now[0] = 31.0
    assert svc.llm.breaker_state == "half-open"
    assert failed_calls(ask("What is the minimum order?")) == 1  # one failed probe opens it again
    assert svc.llm.breaker_state == "open"
    now[0] = 62.0
    svc.simulate([])
    assert ask("What is the minimum order?").route == "policy"
    assert svc.llm.breaker_state == "closed"


def test_guard_down_blocks_everything(chat):
    svc, adapter, ask = chat("guard-down")
    for text in ("Hi there", "Where is my order O-5531?", "What is the minimum order?"):
        reply = ask(text)
        assert reply.route == "blocked" and reply.text == BLOCKED_IN
        assert reply.trace["guards"]["input"]["reason"] == "guard_unavailable"
    assert adapter.calls == []
    svc.simulate([])
    assert ask("Hi there").text == SMALL_TALK


def test_unknown_fault_is_refused(chat):
    with pytest.raises(ValueError, match="unknown fault"):
        chat("gpu-down")


def test_a_node_outage_does_not_open_the_provider_breaker(settings):
    from fakes import FakeAdapter

    llm = LLMClient(settings.cfg, FaultAdapter(FakeAdapter({"intent": RuntimeError("503")})), sleep=lambda s: None)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            llm.generate("intent", [{"role": "user", "content": "q"}])
    assert llm.node.state == "open" and llm.breaker_state == "closed"
