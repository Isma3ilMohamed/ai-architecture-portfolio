"""Vector DB: SQLite stand-in for pgvector.

Chunks are stored with their metadata and the embedding model + version. A search applies the
audience and valid_until filter in the SQL first, then ranks only what is left, so another
distributor's terms or an expired document are never candidates (04, section 4).
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np

from .embedding import EmbeddingMismatch

SCHEMA = """
CREATE TABLE IF NOT EXISTS index_meta (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  embedding_model TEXT NOT NULL,
  embedding_version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
  chunk_id TEXT PRIMARY KEY,
  doc_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  title TEXT NOT NULL,
  section TEXT NOT NULL,
  text TEXT NOT NULL,
  audience TEXT NOT NULL,
  valid_until TEXT NOT NULL,
  embedding_model TEXT NOT NULL,
  embedding_version TEXT NOT NULL,
  vector BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_filter ON chunks (audience, valid_until);
"""

TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower().replace(",", ""))


class VectorDBDown(RuntimeError):
    pass


@dataclass
class Candidate:
    chunk_id: str
    doc_id: str
    title: str
    section: str
    text: str
    scores: dict = field(default_factory=dict)


def rrf(rankings: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    """Reciprocal rank fusion: score = sum of 1 / (k + rank) over the lists, rank from 1."""
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking, start=1):
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (k + rank)
    return sorted(fused.items(), key=lambda kv: kv[1], reverse=True)


class VectorDB:
    def __init__(self, path: Path):
        self.path = path
        # The UI calls from more than one thread, one message at a time.
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.simulate_down = False  # PoC only, see AssistService.simulate
        self.conn.executescript(SCHEMA)

    # ---- write side (Lane A only) ----
    def index_meta(self) -> tuple[str, str] | None:
        row = self.conn.execute("SELECT embedding_model, embedding_version FROM index_meta").fetchone()
        return (row[0], row[1]) if row else None

    def set_index_meta(self, model: str, version: str) -> None:
        current = self.index_meta()
        if current and current != (model, version):
            raise EmbeddingMismatch(
                f"index was built with {current[0]} {current[1]}, not {model} {version}: "
                "rebuild it (ingest --rebuild) instead of mixing vectors"
            )
        self.conn.execute(
            "INSERT OR REPLACE INTO index_meta (id, embedding_model, embedding_version) VALUES (1, ?, ?)",
            (model, version),
        )

    def replace_document(self, doc_id: str, rows: list[dict]) -> None:
        """Upsert one document: its old chunks go, the new version's chunks come in, in one transaction."""
        with self.conn:
            self.conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            self.conn.executemany(
                """INSERT INTO chunks (chunk_id, doc_id, version, title, section, text, audience,
                   valid_until, embedding_model, embedding_version, vector)
                   VALUES (:chunk_id, :doc_id, :version, :title, :section, :text, :audience,
                   :valid_until, :embedding_model, :embedding_version, :vector)""",
                [{**r, "vector": np.asarray(r["vector"], dtype=np.float32).tobytes()} for r in rows],
            )

    def clear(self) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM chunks")
            self.conn.execute("DELETE FROM index_meta")

    def count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]

    # ---- read side (Lane B) ----
    def _filtered(self, audiences: list[str], today: date, model: str, version: str):
        marks = ",".join("?" for _ in audiences)
        return self.conn.execute(
            f"""SELECT chunk_id, doc_id, title, section, text, vector FROM chunks
                WHERE audience IN ({marks}) AND valid_until >= ?
                  AND embedding_model = ? AND embedding_version = ?
                ORDER BY chunk_id""",
            (*audiences, today.isoformat(), model, version),
        ).fetchall()

    def search(self, query_vec, query_text: str, audiences: list[str], today: date,
               mode: str = "dense", k: int = 20, rrf_k: int = 60) -> list[Candidate]:
        """query_vec is an Embeddings object for one query. Returns up to k candidates."""
        if self.simulate_down:
            raise VectorDBDown("simulated Vector DB outage")
        meta = self.index_meta()
        if meta is None:
            raise RuntimeError("the index is empty: run `python -m assist ingest` first")
        if meta != (query_vec.model, query_vec.version):
            raise EmbeddingMismatch(
                f"query embedded with {query_vec.model} {query_vec.version}, "
                f"index built with {meta[0]} {meta[1]}: refusing to search"
            )
        rows = self._filtered(audiences, today, meta[0], meta[1])
        if not rows:
            return []
        cands = {r[0]: Candidate(r[0], r[1], r[2], r[3], r[4]) for r in rows}
        matrix = np.stack([np.frombuffer(r[5], dtype=np.float32) for r in rows])
        dense = matrix @ query_vec.vectors[0]
        dense_rank = [rows[i][0] for i in np.argsort(-dense, kind="stable")][:k]
        for i, r in enumerate(rows):
            cands[r[0]].scores["dense"] = round(float(dense[i]), 4)

        if mode == "dense":
            order = dense_rank
        elif mode == "hybrid":
            from rank_bm25 import BM25Okapi

            bm25 = BM25Okapi([tokenize(r[4]) for r in rows])
            sparse = bm25.get_scores(tokenize(query_text))
            sparse_rank = [rows[i][0] for i in np.argsort(-sparse, kind="stable")][:k]
            for i, r in enumerate(rows):
                cands[r[0]].scores["bm25"] = round(float(sparse[i]), 4)
            fused = rrf([dense_rank, sparse_rank], k=rrf_k)
            for cid, s in fused:
                cands[cid].scores["rrf"] = round(s, 5)
            order = [cid for cid, _ in fused]
        else:
            raise ValueError(f"unknown retrieval mode {mode!r}")

        seen, out = set(), []
        for cid in order:  # dedup: a chunk id appears once even if both lists had it
            if cid not in seen:
                seen.add(cid)
                out.append(cands[cid])
        return out[:k]
