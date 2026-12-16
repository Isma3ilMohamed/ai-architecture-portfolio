"""Embedding service: one pinned model for both lanes.

Every call returns the model name and version with the vectors. The Vector DB stores them with
each chunk and refuses a query embedded with anything else (S5: same model for index and query).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np


def _quiet_hf() -> None:
    # Keep the CLI output readable: no download or weight-loading progress bars.
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    os.environ.setdefault("HF_HUB_VERBOSITY", "error")
    from transformers.utils import logging as hf_logging

    hf_logging.disable_progress_bar()


class EmbeddingMismatch(RuntimeError):
    pass


@dataclass
class Embeddings:
    vectors: np.ndarray  # shape (n, dim), L2-normalised
    model: str
    version: str


class Embedder:
    """sentence-transformers model, loaded on first use."""

    def __init__(self, model: str, version: str):
        self.model = model
        self.version = version
        self._st = None

    def load(self) -> None:
        if self._st is None:
            _quiet_hf()
            from sentence_transformers import SentenceTransformer

            self._st = SentenceTransformer(self.model)

    def embed(self, texts: list[str]) -> Embeddings:
        self.load()
        vecs = self._st.encode(texts, normalize_embeddings=True, convert_to_numpy=True)
        return Embeddings(np.asarray(vecs, dtype=np.float32), self.model, self.version)


class Reranker:
    """Cross-encoder re-ranker, loaded on first use. Higher score means more relevant."""

    def __init__(self, model: str):
        self.model = model
        self._ce = None

    def load(self) -> None:
        if self._ce is None:
            _quiet_hf()
            from sentence_transformers import CrossEncoder

            self._ce = CrossEncoder(self.model)

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        self.load()
        return [float(s) for s in self._ce.predict([(query, t) for t in texts])]
