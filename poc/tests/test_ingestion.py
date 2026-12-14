"""Lane A: PII scrub, scan detection, chunk metadata."""
import json
import sqlite3

from assist import pii


def test_phone_becomes_keyed_token():
    text, n = pii.scrub("call Mona on 01012345678 today", key=b"k1")
    assert n == 1
    assert "01012345678" not in text
    assert text == f"call Mona on {pii.phone_token('01012345678', b'k1')} today"
    # Keyed: another key gives another token, so a plain hash table of phones is useless.
    assert pii.phone_token("01012345678", b"k1") != pii.phone_token("01012345678", b"k2")


def test_not_a_phone_is_left_alone():
    assert pii.scrub("minimum order 1,500 EGP, order O-5531, 2026-12-17")[1] == 0


def test_no_phone_reaches_the_index(settings):
    conn = sqlite3.connect(settings.vector_db)
    texts = [r[0] for r in conn.execute("SELECT text FROM chunks")]
    assert texts and not any(pii.PHONE_RE.search(t) for t in texts)
    assert any("[PHONE:" in t for t in texts)  # the damaged-cartons note kept a token instead


def test_scanned_file_goes_to_ops_review_not_the_index(settings):
    conn = sqlite3.connect(settings.vector_db)
    assert conn.execute("SELECT COUNT(*) FROM chunks WHERE doc_id = 'al-hoda-credit-scan'").fetchone()[0] == 0
    log = [json.loads(line) for line in (settings.data_dir / "ops_review.jsonl").read_text().splitlines()]
    assert [e["doc_id"] for e in log] == ["al-hoda-credit-scan"]


def test_every_chunk_carries_the_embedding_model_and_version(settings):
    conn = sqlite3.connect(settings.vector_db)
    rows = conn.execute("SELECT DISTINCT embedding_model, embedding_version FROM chunks").fetchall()
    assert rows == [("fake-embedder", "v1")]
