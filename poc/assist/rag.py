"""RAG service (Assist): routing, Retrieve + re-rank, generation, Fallback and Response.

One message takes one path (04, section 4):
  small_talk -> fixed reply            lookup -> Read-only lookup + template, no LLM (P1)
  policy     -> retrieve, re-rank, generate, Output safeguard
  high_risk  -> handoff_to_support     other  -> fixed reply offering support
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date

from . import pii
from .context import ContextBuilder, HistoryManager, Session
from .embedding import Embedder, Reranker
from .llm_client import CircuitOpen, FaultAdapter, GroqAdapter, LLMClient, LLMError
from .lookup import Lookup, order_template
from .safeguards import InputSafeguard, OutputSafeguard
from .trace import Trace, TraceWriter
from .vector_db import Candidate, VectorDB, VectorDBDown

SMALL_TALK = "Hi! I'm Tawreed's assistant for orders, offers and policies. How can I help?"
OTHER = ("I can help with your orders, offers and Tawreed policies. For anything else, "
         "I can connect you to Tawreed support.")
BLOCKED_IN = ("I can't help with that request. I can answer questions about your own orders, "
              "offers and Tawreed policies.")
BLOCKED_OUT = "I can't give a reliable answer to that. Would you like to talk to Tawreed support?"
DONT_KNOW = "I don't know. The documents I can use don't cover that. You can talk to Tawreed support."
HANDOFF = "I've passed this to Tawreed support with our conversation (ticket {ticket}). Someone will contact you soon."
FALLBACK = ("I couldn't find a reliable answer. The closest help article is \"{title}\". "
            "You can also talk to Tawreed support.")

# Failure switches for the demo: name -> the outage it stands for.
FAULTS = {
    "retrieval-down": "Vector DB down",
    "provider-down": "LLM provider down",
    "guard-down": "Input safeguard down",
}

ANSWER_PROMPT = """You are Tawreed's assistant for small retailers. Answer the retailer's question
using only the sources below. Each source starts with its id in brackets. Rules:
- Use only facts from the sources. Copy numbers exactly as written in the sources.
- After each fact, cite its source id in square brackets, like [al-nour-terms#minimum-order].
  Never cite by position, like [1].
- If the sources do not answer the question, reply exactly: I don't know.
- Two or three short sentences. Reply in the language the question is written in: an English
  question gets an English answer, even when the sources or names are Egyptian. No phone numbers.

Sources:
{sources}

Last turns:
{turns}

Question: {question}"""


# gpt-oss writes its own typography: U+2011 hyphens, narrow no-break spaces, and citations in
# lenticular brackets. Turn them into plain ASCII so citations parse and the text reads the same.
MODEL_TEXT = str.maketrans({
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2212": "-",
    "\u00a0": " ", "\u202f": " ", "\u2009": " ",
    "\u3010": "[", "\u3011": "]",
})


def clean_model_text(text: str) -> str:
    return text.translate(MODEL_TEXT).strip()


def handoff_reason(text: str) -> str:
    low = text.lower()
    if re.search(r"lawyer|court|sue|legal|police", low):
        return "legal_threat"
    if re.search(r"charged|payment|paid twice|refund (not|never)|money", low):
        return "payment_dispute"
    return "complaint"


@dataclass
class Reply:
    text: str
    route: str
    intent: str | None = None
    standalone_query: str | None = None
    kept: list[Candidate] = field(default_factory=list)
    raw_answer: str | None = None
    number_check: str | None = None
    trace: dict = field(default_factory=dict)


class AssistService:
    def __init__(self, cfg, llm: LLMClient, embedder, reranker, vdb: VectorDB, lookup: Lookup,
                 history: HistoryManager, traces: TraceWriter | None, today: date | None = None):
        self.cfg, self.llm, self.embedder, self.reranker = cfg, llm, embedder, reranker
        self.vdb, self.lookup, self.history, self.traces = vdb, lookup, history, traces
        self.input_guard = InputSafeguard(llm, cfg)
        self.output_guard = OutputSafeguard(llm, cfg)
        self.builder = ContextBuilder(llm)
        r = cfg["retrieval"]
        self.mode, self.k, self.keep, self.rrf_k = r["mode"], r["k"], r["keep"], r["rrf_k"]
        self.threshold = cfg["reranker"]["threshold"]
        self.today = today
        self.faults: list[str] = []
        # Read once at start-up: the Fallback must work while the Vector DB is down.
        row = vdb.conn.execute("SELECT title FROM chunks WHERE doc_id LIKE 'help-%' ORDER BY doc_id").fetchone()
        self.help_title = row[0] if row else "Help center"

    def simulate(self, names) -> None:
        """Switch simulated failures on, and every other one off. For the PoC and its demo only:
        nothing turns these on by default, and the real system has no such switch."""
        unknown = set(names) - set(FAULTS)
        if unknown:
            raise ValueError(f"unknown fault {', '.join(sorted(unknown))}; choose from {', '.join(FAULTS)}")
        self.faults = [f for f in FAULTS if f in names]
        self.vdb.simulate_down = "retrieval-down" in names
        self.llm.adapter.down = "provider-down" in names
        self.input_guard.simulate_down = "guard-down" in names

    def new_session(self, retailer_id: str) -> Session:
        found = self.lookup.retailer(retailer_id)
        if found is None:
            raise ValueError(f"unknown retailer {retailer_id}")
        return Session(retailer_id, found[0], found[1], self.history.start(retailer_id))

    # ---- Retrieve + re-rank ----
    def retrieve(self, query: str, session: Session, mode: str | None = None) -> list[Candidate]:
        emb = self.embedder.embed([query])
        cands = self.vdb.search(emb, query, session.audiences, self.today or date.today(),
                                mode=mode or self.mode, k=self.k, rrf_k=self.rrf_k)
        scores = self.reranker.score(query, [c.text for c in cands])
        for c, s in zip(cands, scores):
            c.scores["rerank"] = round(s, 4)
        return sorted(cands, key=lambda c: c.scores["rerank"], reverse=True)[: self.keep]

    def fallback_title(self, kept: list[Candidate]) -> str:
        for c in kept:
            if c.doc_id.startswith("help-"):
                return c.title
        return self.help_title

    def _policy(self, ctx, session: Session, trace: Trace, reply: Reply) -> str:
        if self.llm.is_open:
            reply.route = "fallback"
            trace.set(route="fallback", fallback_reason="provider_circuit_open")
            return FALLBACK.format(title=self.fallback_title([]))
        try:
            with trace.step("retrieve_rerank"):
                kept = self.retrieve(ctx.standalone_query, session)
        except (VectorDBDown, sqlite3.Error):
            reply.route = "fallback"
            trace.set(route="fallback", fallback_reason="vector_db_down")
            return FALLBACK.format(title=self.fallback_title([]))
        reply.kept = kept
        trace.set(chunks=[{"chunk_id": c.chunk_id, **c.scores} for c in kept])
        if not kept or kept[0].scores["rerank"] < self.threshold:
            reply.route = "fallback"
            trace.set(route="fallback", fallback_reason="below_rerank_threshold")
            return FALLBACK.format(title=self.fallback_title(kept))

        sources = "\n".join(f"[{c.chunk_id}] {c.text}" for c in kept)
        turns = "\n".join(f"Retailer: {u}\nAssistant: {a}" for u, a in self.history.recent(session.conversation_id))
        prompt = ANSWER_PROMPT.format(sources=sources, turns=turns or "(none)", question=ctx.standalone_query)
        try:
            with trace.step("generate"):
                answer = self.llm.generate("answer", [{"role": "user", "content": prompt}])
            answer = clean_model_text(answer)
        except (CircuitOpen, LLMError) as e:
            reply.route = "fallback"
            trace.set(route="fallback", fallback_reason=f"generation_failed: {str(e)[:80]}")
            return FALLBACK.format(title=self.fallback_title(kept))
        reply.raw_answer = answer
        if answer.lower().startswith("i don't know") or answer.lower().startswith("i do not know"):
            reply.route = "dont_know"
            return DONT_KNOW

        with trace.step("output_safeguard"):
            results = self.output_guard.check(answer, {c.chunk_id: c.text for c in kept})
        reply.number_check = results[0].reason
        trace.data["guards"]["output"] = [r.__dict__ for r in results]
        if not all(r.allowed for r in results):
            reply.route = "blocked_output"
            trace.set(blocked_answer=pii.mask(answer))  # what the model wrote, for the ops review
            return BLOCKED_OUT
        titles = []
        for c in kept:
            if c.chunk_id in self.output_guard.cited_ids(answer) and f"{c.title} ({c.section})" not in titles:
                titles.append(f"{c.title} ({c.section})")
        return answer + ("\nSources: " + "; ".join(titles) if titles else "")

    def handle(self, session: Session, message: str) -> Reply:
        trace = Trace(session.conversation_id, session.retailer_id, message)
        self.llm.take_calls()
        reply = Reply(text="", route="")

        with trace.step("input_safeguard"):
            guard, masked = self.input_guard.check(message, session.retailer_id)
        trace.data["guards"]["input"] = guard.__dict__
        if not guard.allowed:
            reply.route, text = "blocked", BLOCKED_IN
        else:
            with trace.step("context_builder"):
                ctx = self.builder.build(masked, session, self.history)
            reply.intent, reply.standalone_query = ctx.intent, ctx.standalone_query
            trace.set(intent=ctx.intent, rewritten_query=ctx.standalone_query)
            reply.route = ctx.intent
            if ctx.intent == "small_talk":
                text = SMALL_TALK
            elif ctx.intent == "lookup":
                with trace.step("lookup"):
                    row = self.lookup.call("get_order_status", {"order_id": ctx.order_id}, session) if ctx.order_id else None
                    text = order_template(ctx.order_id, row)
                    check = self.output_guard.number_check(text, {}, [row] if row else [{"order_id": ctx.order_id or ""}])
                reply.number_check = check.reason
                trace.data["guards"]["output"] = [check.__dict__]
                trace.set(lookup={"tool": "get_order_status", "found": row is not None})
                if not check.allowed:
                    reply.route, text = "blocked_output", BLOCKED_OUT
            elif ctx.intent == "high_risk":
                reason = handoff_reason(masked)
                self.lookup.check("handoff_to_support", {"conversation_id": session.conversation_id, "reason": reason})
                self.history.add_turn(session.conversation_id, masked, "(handed off to support)", ctx.intent)
                ticket = self.history.open_ticket(session.conversation_id, session.retailer_id, reason)
                trace.set(handoff_reason=reason, ticket_id=ticket)
                text = HANDOFF.format(ticket=ticket)
                reply.route = "handoff"
            elif ctx.intent == "policy":
                reply.route = "policy"
                text = self._policy(ctx, session, trace, reply)
            else:
                text = OTHER
        if reply.route != "handoff":
            self.history.add_turn(session.conversation_id, masked, text, reply.intent)
        with trace.step("summary"):
            self.history.maybe_summarise(session.conversation_id)
        trace.data["route"] = trace.data.get("route") or reply.route
        trace.set(simulated_faults=list(self.faults), breaker=self.llm.breaker_state)
        reply.text = text
        reply.trace = trace.finish(text, self.llm.take_calls())
        if self.traces:
            self.traces.write(reply.trace)
        return reply


def build_service(settings, adapter=None, embedder=None, reranker=None, mode: str | None = None,
                  today: date | None = None) -> AssistService:
    cfg = settings.cfg
    if mode:
        cfg = {**cfg, "retrieval": {**cfg["retrieval"], "mode": mode}}
    llm = LLMClient(cfg, FaultAdapter(adapter or GroqAdapter()))
    if embedder is None:
        embedder = Embedder(cfg["embedding"]["model"], str(cfg["embedding"]["version"]))
        embedder.load()  # load at start-up so the first question's latency is real
    if reranker is None:
        reranker = Reranker(cfg["reranker"]["model"])
        reranker.load()
    history = HistoryManager(settings.chat_db, llm, cfg["history"]["window"], cfg["history"]["summary_after"])
    return AssistService(cfg, llm, embedder, reranker, VectorDB(settings.vector_db),
                         Lookup(settings.tools_yaml, settings.orders_db), history,
                         TraceWriter(settings.traces_dir), today)
