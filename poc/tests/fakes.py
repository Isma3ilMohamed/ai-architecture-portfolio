"""Offline stand-ins: no network, no model downloads."""
from __future__ import annotations

import hashlib
import json

import numpy as np

from assist.embedding import Embeddings
from assist.llm_client import Completion
from assist.vector_db import tokenize


class FakeEmbedder:
    """Hashed bag of words. Same interface as the Embedding service."""

    def __init__(self, model: str = "fake-embedder", version: str = "v1", dim: int = 256):
        self.model, self.version, self.dim = model, version, dim

    def embed(self, texts):
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            for tok in tokenize(t):
                out[i, int(hashlib.md5(tok.encode()).hexdigest(), 16) % self.dim] += 1.0
            n = np.linalg.norm(out[i])
            if n:
                out[i] /= n
        return Embeddings(out, self.model, self.version)


class FakeReranker:
    """Score = number of query words found in the text."""

    def score(self, query, texts):
        q = set(tokenize(query))
        return [float(len(q & set(tokenize(t)))) for t in texts]


class FakeAdapter:
    """Answers by task. `answers` maps a task to a string or a function(messages) -> string."""

    name = "fake"

    def __init__(self, answers: dict | None = None):
        self.answers = {
            "guard_in": "0.01",
            "guard_out": json.dumps({"violation": 0, "category": None, "rationale": "ok"}),
            "intent": json.dumps({"intent": "other", "standalone_query": "", "order_id": None}),
            "summary": "summary",
            "answer": "I don't know.",
            **(answers or {}),
        }
        self.calls: list[tuple[str, list]] = []

    def complete(self, model, messages, params, timeout, task=""):
        self.calls.append((task, messages))
        ans = self.answers[task]
        text = ans(messages) if callable(ans) else ans
        if isinstance(text, Exception):
            raise text
        return Completion(text, 10, 5)

    def tasks_called(self):
        return [t for t, _ in self.calls]
