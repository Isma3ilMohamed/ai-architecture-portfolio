from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

POC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(POC))
sys.path.insert(0, str(POC / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fakes import FakeAdapter, FakeEmbedder, FakeReranker  # noqa: E402
from seed_orders import seed  # noqa: E402

from assist.ingestion import ingest  # noqa: E402
from assist.rag import build_service  # noqa: E402
from assist.settings import load_settings  # noqa: E402
from assist.vector_db import VectorDB  # noqa: E402

TODAY = date(2026, 12, 14)


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("PII_HMAC_KEY", "test-key")
    s = load_settings(data_dir=tmp_path)
    seed(s.orders_db)
    ingest(s.docs_dir, VectorDB(s.vector_db), FakeEmbedder(), tmp_path / "ops_review.jsonl")
    return s


@pytest.fixture
def make_service(settings):
    """make_service(answers) -> (service, fake adapter)."""

    def _make(answers=None, mode=None):
        adapter = FakeAdapter(answers)
        svc = build_service(settings, adapter=adapter, embedder=FakeEmbedder(), reranker=FakeReranker(),
                            mode=mode, today=TODAY)
        return svc, adapter

    return _make
