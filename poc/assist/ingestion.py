"""Lane A, reduced: Detect + parse, PII scrub, Chunking & metadata tagging, upsert.

A real document goes Object storage -> Detect + parse -> PII scrub -> Chunking -> Embedding ->
Vector DB. Here the documents are Markdown files with front matter. A file with almost no text
counts as a scan: in the real system it goes to OCR and low-confidence pages go to the Ops review
queue. The PoC only logs it to the review list and does not index it.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import pii
from .vector_db import VectorDB

SCANNED_BELOW_CHARS = 50
REQUIRED_META = ("doc_id", "version", "owner", "audience", "valid_until")


@dataclass
class DocResult:
    doc_id: str
    status: str          # indexed | ops_review
    chunks: int = 0
    phones_scrubbed: int = 0
    valid_until: str = ""
    audience: str = ""


def parse(path: Path) -> tuple[dict, str]:
    raw = path.read_text()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    if not m:
        raise ValueError(f"{path.name}: no front matter")
    meta = yaml.safe_load(m.group(1))
    missing = [k for k in REQUIRED_META if k not in meta]
    if missing:
        raise ValueError(f"{path.name}: front matter is missing {missing}")
    meta["valid_until"] = str(meta["valid_until"])
    return meta, m.group(2)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def chunk_by_heading(doc_id: str, body: str) -> tuple[str, list[dict]]:
    """One chunk per '## ' section. The document title goes in front of each chunk's text."""
    title_m = re.search(r"^# (.+)$", body, re.M)
    title = title_m.group(1).strip() if title_m else doc_id
    chunks = []
    for part in re.split(r"^## ", body, flags=re.M)[1:]:
        heading, _, text = part.partition("\n")
        text = " ".join(text.split())
        if text:
            chunks.append({
                "chunk_id": f"{doc_id}#{slug(heading)}",
                "section": heading.strip(),
                "text": f"{title}. {heading.strip()}. {text}",
            })
    return title, chunks


def ingest(docs_dir: Path, db: VectorDB, embedder, review_log: Path, rebuild: bool = False) -> list[DocResult]:
    if rebuild:
        db.clear()
    db.set_index_meta(embedder.model, embedder.version)
    results = []
    for path in sorted(docs_dir.glob("*.md")):
        meta, body = parse(path)
        doc_id = meta["doc_id"]
        # Detect: text under ~50 characters means a scanned page with no text layer.
        if len(body.strip()) < SCANNED_BELOW_CHARS:
            with review_log.open("a") as f:
                f.write(json.dumps({"doc_id": doc_id, "file": path.name,
                                    "reason": "scanned: no text layer"}) + "\n")
            results.append(DocResult(doc_id, "ops_review", audience=meta["audience"],
                                     valid_until=meta["valid_until"]))
            continue
        # PII scrub before chunking, so no chunk or vector ever holds a phone number.
        clean, phones = pii.scrub(body)
        title, chunks = chunk_by_heading(doc_id, clean)
        emb = embedder.embed([c["text"] for c in chunks])
        rows = [{
            **c, "doc_id": doc_id, "version": int(meta["version"]), "title": title,
            "audience": meta["audience"], "valid_until": meta["valid_until"],
            "embedding_model": emb.model, "embedding_version": emb.version, "vector": emb.vectors[i],
        } for i, c in enumerate(chunks)]
        db.replace_document(doc_id, rows)
        results.append(DocResult(doc_id, "indexed", len(rows), phones, meta["valid_until"], meta["audience"]))
    return results
