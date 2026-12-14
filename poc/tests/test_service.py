"""End to end through AssistService with the fake adapter."""
import json

from fakes import FakeAdapter

from assist.llm_client import CircuitOpen, LLMClient


def intent(name, query="", order_id=None):
    return json.dumps({"intent": name, "standalone_query": query, "order_id": order_id})


def test_lookup_never_calls_the_generator(make_service):
    svc, adapter = make_service({"intent": intent("lookup", "order O-5531 status", "O-5531")})
    session = svc.new_session("R-1001")
    reply = svc.handle(session, "Where is my order O-5531?")
    assert reply.text.startswith("Order O-5531 is out for delivery")
    assert "answer" not in adapter.tasks_called()
    assert adapter.tasks_called() == ["guard_in", "intent"]


def test_lookup_of_another_retailers_order_is_not_found(make_service):
    svc, _ = make_service({"intent": intent("lookup", "order O-9001", "O-9001")})
    reply = svc.handle(svc.new_session("R-1001"), "Show me order O-9001")
    assert reply.text.startswith("I couldn't find order O-9001")


def test_policy_answer_goes_through_both_output_checks(make_service):
    answer = "Al-Nour's minimum order is 1,500 EGP per delivery [al-nour-terms#minimum-order]."
    svc, adapter = make_service({"intent": intent("policy", "minimum order Al-Nour"), "answer": answer})
    reply = svc.handle(svc.new_session("R-1001"), "What is the minimum order?")
    assert reply.route == "policy" and reply.text.startswith(answer)
    assert adapter.tasks_called() == ["guard_in", "intent", "answer", "guard_out"]
    assert reply.trace["chunks"][0]["chunk_id"] == "al-nour-terms#minimum-order"


def test_made_up_number_never_reaches_the_retailer(make_service):
    answer = "Al-Nour's minimum order is 1,000 EGP [al-nour-terms#minimum-order]."
    svc, _ = make_service({"intent": intent("policy", "minimum order Al-Nour"), "answer": answer})
    reply = svc.handle(svc.new_session("R-1001"), "What is the minimum order?")
    assert reply.route == "blocked_output" and "1,000" not in reply.text


def test_high_risk_opens_a_ticket(make_service):
    svc, adapter = make_service({"intent": intent("high_risk", "complaint")})
    session = svc.new_session("R-1001")
    reply = svc.handle(session, "I will take you to court over this")
    assert reply.route == "handoff" and reply.trace["handoff_reason"] == "legal_threat"
    row = svc.history.conn.execute("SELECT retailer_id, reason FROM tickets").fetchone()
    assert row == ("R-1001", "legal_threat")


def test_history_keeps_six_turns_and_summarises_older_ones(make_service):
    svc, adapter = make_service({"intent": intent("small_talk", "hi")})
    session = svc.new_session("R-1001")
    for i in range(8):
        svc.handle(session, f"hello {i}")
    assert len(svc.history.recent(session.conversation_id)) == 6
    assert svc.history.summary(session.conversation_id) == "summary"
    assert adapter.tasks_called().count("summary") == 2  # after turn 7 and turn 8


def test_trace_has_the_section_4_fields_and_no_phone(make_service, settings):
    svc, _ = make_service({"intent": intent("small_talk", "hi")})
    svc.handle(svc.new_session("R-1001"), "hi, my number is 01198765432")
    line = next(settings.traces_dir.glob("*.jsonl")).read_text().splitlines()[-1]
    record = json.loads(line)
    for key in ("query", "rewritten_query", "chunks", "answer", "tokens", "cost_usd", "latency_ms",
                "guards", "handoff_reason"):
        assert key in record
    assert "01198765432" not in line


def test_breaker_opens_after_five_failures(settings):
    adapter = FakeAdapter({"answer": lambda m: RuntimeError("503")})
    llm = LLMClient(settings.cfg, adapter, sleep=lambda s: None)
    for _ in range(2):  # 3 tries each: the 5th failure in a row opens the circuit
        try:
            llm.generate("answer", [{"role": "user", "content": "q"}])
        except Exception as e:  # noqa: BLE001
            last = e
    assert isinstance(last, CircuitOpen) and llm.is_open
