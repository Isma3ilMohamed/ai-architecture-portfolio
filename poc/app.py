"""Demo UI for the PoC: a thin view over AssistService. Run from poc/:

    streamlit run app.py

Everything on screen comes from the reply and its trace, the same data the CLI prints. There is no
routing, prompt or model here.
"""
from __future__ import annotations

import json
import threading
from datetime import date

import streamlit as st

from assist import pii
from assist.__main__ import DEMO_SCRIPT
from assist.ingestion import SCANNED_BELOW_CHARS, parse
from assist.llm_client import LLMError
from assist.rag import FAULTS, build_service
from assist.safeguards import OutputSafeguard
from assist.settings import load_settings
from assist.trace import step_rows
from evals.run_eval import GATES

RETAILERS = {"R-1001": "R-1001 (buys from Al-Nour)", "R-2002": "R-2002 (buys from Al-Hoda)"}
EXAMPLES = DEMO_SCRIPT + ["I was charged twice, I want my money back now"]

FAULT_HELP = {
    "retrieval-down": "Document questions get the Fallback. Lookups and small talk keep working.",
    "provider-down": "Answers fail. After 5 failures in a row the breaker opens for 30 s and the Fallback "
                     "replies at once. The real system switches to provider B; the PoC has one provider.",
    "guard-down": "Nothing can be scanned, so every message is blocked (fail closed).",
}

ROUTES = {  # trace route -> badge label, colour
    "small_talk": ("small talk", "gray"),
    "policy": ("document answer", "green"),
    "dont_know": ("document answer: I don't know", "gray"),
    "lookup": ("lookup", "blue"),
    "blocked": ("blocked", "red"),
    "blocked_output": ("blocked by the Output safeguard", "red"),
    "fallback": ("fallback", "orange"),
    "handoff": ("handed to support", "violet"),
    "other": ("out of scope", "gray"),
}
BREAKER_COLOURS = {"closed": "green", "open": "red", "half-open": "orange"}


@st.cache_resource(show_spinner="Loading the models...")
def load():
    """One service for the app. The lock keeps it to one message at a time."""
    settings = load_settings()
    return settings, build_service(settings), threading.Lock()


def new_conversation() -> None:
    st.session_state.session = None
    st.session_state.messages = []


def md(text: str) -> str:
    """Model and user text for st.markdown: no LaTeX from dollar signs, line breaks kept."""
    return text.replace("$", r"\$").replace("\n", "  \n")


def show_reply(trace: dict) -> None:
    route = trace["route"]
    label, colour = ROUTES.get(route, (route, "gray"))
    st.markdown(md(trace["answer"]))
    st.badge(label, color=colour)

    cited = set(OutputSafeguard.cited_ids(trace["answer"])) if route == "policy" else set()
    cols = st.columns(4)
    cols[0].metric("LLM calls", len(trace["llm_calls"]), help="Includes failed tries.")
    cols[1].metric("Total latency", f"{trace['latency_ms']['total'] / 1000:.2f} s")
    cols[2].metric("Cost (USD)", f"{trace['cost_usd']:.5f}")
    cols[3].metric("Sources cited", len(cited))

    with st.expander("How this answer was produced"):
        st.table([{"Step": s, "Detail": d, "ms": ms} for s, d, ms in step_rows(trace)])
        if trace["rewritten_query"]:
            st.markdown("**Standalone query**")
            st.text(trace["rewritten_query"])
        if trace["chunks"]:
            st.markdown("**Chunks kept after re-ranking**")
            st.table([{"Chunk": c["chunk_id"], "Re-rank score": f"{c['rerank']:.2f}",
                       "Cited": "yes" if c["chunk_id"] in cited else "no"} for c in trace["chunks"]])
        guards = [("Input safeguard", trace["guards"].get("input"))]
        guards += zip(["Output safeguard: numbers", "Output safeguard: policy"], trace["guards"].get("output", []))
        st.markdown("**Guard results**")
        st.table([{"Guard": name, "Result": "pass" if g["allowed"] else "BLOCK", "Reason": g["reason"]}
                  for name, g in guards if g])
        if trace.get("fallback_reason"):
            st.markdown("**Fallback reason**")
            st.text(trace["fallback_reason"])
        if trace.get("handoff_reason"):
            st.markdown("**Handoff reason**")
            st.text(f"{trace['handoff_reason']}, ticket {trace.get('ticket_id')}")


def chat_tab(svc, lock, faults: list[str]) -> None:
    st.caption("Examples. Send them in order: the third one needs the second.")
    cols = st.columns(2)
    sent = None
    for i, text in enumerate(EXAMPLES):
        if cols[i % 2].button(text, key=f"example-{i}", width="stretch"):
            sent = text

    log = st.container(height=460, autoscroll=True)  # keeps the newest reply next to the buttons
    sent = st.chat_input("Ask about an order, an offer or a policy") or sent
    with log:
        for trace in st.session_state.messages:
            with st.chat_message("user"):
                st.markdown(md(trace["query"]))
            with st.chat_message("assistant"):
                show_reply(trace)
        if sent:
            with st.chat_message("user"):
                st.markdown(md(pii.mask(sent)))
            with st.chat_message("assistant"):
                with st.spinner("Working..."), lock:
                    svc.simulate(faults)
                    trace = svc.handle(st.session_state.session, sent).trace
                show_reply(trace)
            st.session_state.messages.append(trace)


def eval_tab(settings) -> None:
    st.caption("The newest saved run. This page does not run the eval, to save free-tier quota. "
               "To run it: `python -m assist eval --compare` in the terminal.")
    runs = sorted(settings.eval_runs_dir.glob("run-*.json"))
    if not runs:
        st.info("No eval run yet.")
        return
    run = json.loads(runs[-1].read_text())
    st.markdown(f"**Run of {run['ts'][:16].replace('T', ' ')} UTC** · {len(run['cases'])} cases · "
                f"{run['retrieval']} retrieval")
    rows = []
    for stage, key, label, gate in GATES:
        score = run["scores"].get(key)
        result = "n/a" if score is None else "FAIL" if key in run["gates_failed"] else "pass"
        rows.append({"Stage": stage, "Metric": label, "Score": "n/a" if score is None else f"{score:.2f}",
                     "Gate": f"{gate:.2f}", "Result": result})
    st.table(rows)
    st.markdown("**Models**")
    models = [{"Task": task, "Model": model} for task, model in run["models"].items()]
    models += [{"Task": "embedding", "Model": f"{run['embedding']['model']} {run['embedding']['version']}"},
               {"Task": "re-ranker", "Model": run["reranker"]["model"]}]
    st.table(models)


def documents_tab(settings, session) -> None:
    st.caption(f"What {session.retailer_id} can see. The audience and valid_until filter runs inside the search, "
               "before ranking.")
    rows = []
    for path in sorted(settings.docs_dir.glob("*.md")):
        meta, body = parse(path)
        if len(body.strip()) < SCANNED_BELOW_CHARS:
            visible = "no: scan, waiting for ops review"
        elif meta["valid_until"] < date.today().isoformat():
            visible = "no: expired"
        elif meta["audience"] not in session.audiences:
            visible = "no: another distributor's"
        else:
            visible = "yes"
        rows.append({"Document": meta["doc_id"], "Audience": meta["audience"], "Valid until": meta["valid_until"],
                     "Visible to this retailer": visible})
    st.table(rows)


def breaker_badge(svc) -> None:
    """While the breaker is open, look again every 2 s: it goes half-open on its own."""
    shown = svc.llm.breaker_state

    def draw() -> None:
        state = svc.llm.breaker_state
        st.badge(f"Circuit breaker: {state}", color=BREAKER_COLOURS[state])
        if shown == "open" and state != "open":
            st.rerun()  # redraw the page, which also stops the refresh

    st.fragment(draw, run_every=2 if shown == "open" else None)()


def main() -> None:
    st.set_page_config(page_title="Nabd Assist PoC", layout="wide")
    st.title("Nabd Assist")
    st.caption("Proof of concept. Mock data, English documents, one LLM provider.")
    try:
        settings, svc, lock = load()
    except LLMError as e:
        st.error(str(e))
        st.stop()
    if not settings.orders_db.stat().st_size or not svc.vdb.count():
        st.error("The index is empty. Run `python -m assist ingest` first, then restart the app.")
        st.stop()

    if "messages" not in st.session_state:
        new_conversation()
    with st.sidebar:
        retailer = st.selectbox("Retailer", list(RETAILERS), format_func=RETAILERS.get, on_change=new_conversation)
        st.caption("The retailer id comes from the session, never from the message.")
        st.button("New conversation", on_click=new_conversation)
        st.subheader("Simulate a failure")
        faults = []
        for name, label in FAULTS.items():
            if st.checkbox(label, key=name):
                faults.append(name)
            st.caption(FAULT_HELP[name])
        badge = st.container()
    if st.session_state.session is None:
        with lock:
            st.session_state.session = svc.new_session(retailer)

    chat, evaluation, documents = st.tabs(["Chat", "Evaluation", "Documents"])
    with chat:
        chat_tab(svc, lock, faults)
    with evaluation:
        eval_tab(settings)
    with documents:
        documents_tab(settings, st.session_state.session)
    with badge:  # last, so it shows the state after this message
        breaker_badge(svc)


main()
