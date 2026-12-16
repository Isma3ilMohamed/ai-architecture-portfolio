"""Vector DB filters and the S5 embedding version check."""
import pytest
from conftest import TODAY
from fakes import FakeEmbedder

from assist.context import Session
from assist.embedding import EmbeddingMismatch
from assist.vector_db import VectorDB, rrf

R1001 = Session("R-1001", "al-nour", "Al-Nour", "c-test")
R2002 = Session("R-2002", "al-hoda", "Al-Hoda", "c-test")


def search(settings, query, session, mode="dense", embedder=None):
    emb = (embedder or FakeEmbedder()).embed([query])
    return VectorDB(settings.vector_db).search(emb, query, session.audiences, TODAY, mode=mode, k=20)


@pytest.mark.parametrize("mode", ["dense", "hybrid"])
def test_expired_document_is_never_a_candidate(settings, mode):
    found = search(settings, "summer promo discount soft drinks juices 15%", R1001, mode)
    assert found
    assert not [c for c in found if c.doc_id == "summer-promo-2026"]


@pytest.mark.parametrize("mode", ["dense", "hybrid"])
def test_other_distributor_terms_are_never_a_candidate(settings, mode):
    nour = search(settings, "Al-Hoda Mansoura minimum order", R1001, mode)
    assert not [c for c in nour if c.doc_id == "al-hoda-terms"]
    hoda = search(settings, "Al-Hoda Mansoura minimum order", R2002, mode)
    assert hoda[0].doc_id == "al-hoda-terms"
    assert not [c for c in hoda if c.doc_id == "al-nour-terms"]


def test_query_with_another_embedding_version_is_refused(settings):
    with pytest.raises(EmbeddingMismatch, match="refusing to search"):
        search(settings, "minimum order", R1001, embedder=FakeEmbedder(version="v2"))


def test_index_refuses_vectors_from_another_model(settings):
    with pytest.raises(EmbeddingMismatch, match="rebuild"):
        VectorDB(settings.vector_db).set_index_meta("other-model", "v1")


def test_rrf_merges_and_dedups():
    fused = rrf([["a", "b", "c"], ["b", "d"]], k=60)
    ids = [cid for cid, _ in fused]
    assert ids[0] == "b" and sorted(ids) == ["a", "b", "c", "d"]
