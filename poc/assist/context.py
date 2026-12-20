"""Context builder and History manager.

History manager: the Chatbot DB keeps every turn (masked). The last 6 turns go to the model
verbatim; once a conversation is longer, the older turns fold into a short summary written after
the reply (05, section 3). The Context builder asks the small model for the intent, one
standalone search query and an order id, as strict JSON.
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import pii
from .llm_client import LLMError

INTENTS = ["small_talk", "lookup", "policy", "high_risk", "other"]
ORDER_RE = re.compile(r"\bO-\d{4}\b", re.I)

CHAT_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
  conversation_id TEXT PRIMARY KEY, retailer_id TEXT NOT NULL, summary TEXT DEFAULT '',
  summarised_upto INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS turns (
  conversation_id TEXT NOT NULL, n INTEGER NOT NULL, user_text TEXT NOT NULL, assistant_text TEXT NOT NULL,
  intent TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (conversation_id, n)
);
CREATE TABLE IF NOT EXISTS tickets (
  ticket_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, retailer_id TEXT NOT NULL, reason TEXT NOT NULL,
  transcript TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


@dataclass
class Session:
    """Who is asking. Comes from the session (the JWT in the real system), never from a message."""
    retailer_id: str
    distributor_id: str
    distributor_name: str
    conversation_id: str

    @property
    def audiences(self) -> list[str]:
        return ["all", f"distributor:{self.distributor_id}"]


class HistoryManager:
    def __init__(self, path: Path, llm, window: int = 6, summary_after: int = 6):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.executescript(CHAT_SCHEMA)
        self.llm, self.window, self.summary_after = llm, window, summary_after

    def start(self, retailer_id: str) -> str:
        cid = "c-" + uuid.uuid4().hex[:10]
        with self.conn:
            self.conn.execute("INSERT INTO conversations (conversation_id, retailer_id) VALUES (?, ?)",
                              (cid, retailer_id))
        return cid

    def turns(self, cid: str) -> list[tuple[str, str]]:
        return self.conn.execute("SELECT user_text, assistant_text FROM turns WHERE conversation_id = ? "
                                 "ORDER BY n", (cid,)).fetchall()

    def summary(self, cid: str) -> str:
        row = self.conn.execute("SELECT summary FROM conversations WHERE conversation_id = ?", (cid,)).fetchone()
        return row[0] if row else ""

    def recent(self, cid: str) -> list[tuple[str, str]]:
        return self.turns(cid)[-self.window:]

    def add_turn(self, cid: str, user_text: str, assistant_text: str, intent: str | None) -> None:
        n = len(self.turns(cid))
        with self.conn:
            self.conn.execute("INSERT INTO turns (conversation_id, n, user_text, assistant_text, intent) "
                              "VALUES (?, ?, ?, ?, ?)", (cid, n, pii.mask(user_text), pii.mask(assistant_text), intent))

    def maybe_summarise(self, cid: str) -> bool:
        """After the reply: fold turns older than the window into the summary. Most chats never get here."""
        turns = self.turns(cid)
        if len(turns) <= self.summary_after:
            return False
        upto = self.conn.execute("SELECT summarised_upto FROM conversations WHERE conversation_id = ?",
                                 (cid,)).fetchone()[0]
        older = turns[upto: len(turns) - self.window]
        if not older:
            return False
        text = "\n".join(f"Retailer: {u}\nAssistant: {a}" for u, a in older)
        prompt = ("Update the summary of this support chat in at most 80 words. Keep the distributor, area, "
                  "product and order ids. No phone numbers.\n\n"
                  f"Current summary: {self.summary(cid) or '(none)'}\n\nOlder turns:\n{text}")
        try:
            new = self.llm.generate("summary", [{"role": "user", "content": prompt}])
        except LLMError:
            return False  # the window still works without a summary
        with self.conn:
            self.conn.execute("UPDATE conversations SET summary = ?, summarised_upto = ? WHERE conversation_id = ?",
                              (new.strip(), len(turns) - self.window, cid))
        return True

    def open_ticket(self, cid: str, retailer_id: str, reason: str) -> str:
        tid = "T-" + uuid.uuid4().hex[:6].upper()
        transcript = json.dumps(self.turns(cid), ensure_ascii=False)
        with self.conn:
            self.conn.execute("INSERT INTO tickets (ticket_id, conversation_id, retailer_id, reason, transcript) "
                              "VALUES (?, ?, ?, ?, ?)", (tid, cid, retailer_id, reason, transcript))
        return tid


INTENT_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "context",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "intent": {"type": "string", "enum": INTENTS},
                "standalone_query": {"type": "string"},
                "order_id": {"type": ["string", "null"]},
            },
            "required": ["intent", "standalone_query", "order_id"],
            "additionalProperties": False,
        },
    },
}

INTENT_PROMPT = """You route messages for Tawreed's assistant. Tawreed is a B2B ordering app for
small retailers in Egypt. Read the conversation and the new message, then return JSON.

intent:
- small_talk: greetings, thanks, "who are you".
- lookup: the status, delivery date or details of a specific order the retailer placed
  ("my order", "order O-1234").
- policy: general questions about returns, refunds, damaged goods, delivery days and areas,
  minimum order, credit, promotions, how to use the app. "Does X deliver to Y on Thursday?"
  is policy, not lookup, because it is not about one order.
- high_risk: the retailer wants a person: an angry complaint about Tawreed or a distributor,
  a legal threat, or a payment dispute. A question about how to report damage or return goods
  is policy, even when something went wrong.
- other: anything else.

standalone_query: the new message rewritten as one self-contained search query, using the
conversation and the known facts below to fill in what the message leaves out. Keep distributor
and area names exactly as written.
order_id: an order id like O-1234 if the retailer refers to one, else null.

Known facts: the retailer buys from distributor {distributor}.
Conversation summary: {summary}
Last turns:
{turns}

New message: {message}"""


@dataclass
class Context:
    intent: str
    standalone_query: str
    order_id: str | None


class ContextBuilder:
    def __init__(self, llm):
        self.llm = llm

    def build(self, message: str, session: Session, history: HistoryManager) -> Context:
        last3 = history.recent(session.conversation_id)[-3:]
        turns = "\n".join(f"Retailer: {u}\nAssistant: {a}" for u, a in last3) or "(none)"
        prompt = INTENT_PROMPT.format(distributor=session.distributor_name,
                                      summary=history.summary(session.conversation_id) or "(none)",
                                      turns=turns, message=message)
        try:
            raw = self.llm.generate("intent", [{"role": "user", "content": prompt}], response_format=INTENT_SCHEMA)
            data = json.loads(raw)
        except (LLMError, json.JSONDecodeError):
            data = {"intent": "other", "standalone_query": message, "order_id": None}
        intent = data.get("intent") if data.get("intent") in INTENTS else "other"
        order_id = data.get("order_id")
        m = ORDER_RE.search(message)
        if m:  # an id typed in this message wins over one the model carried over
            order_id = m.group(0).upper()
        return Context(intent, (data.get("standalone_query") or message).strip(), order_id)
