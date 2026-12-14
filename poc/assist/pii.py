"""PII scrub shared by ingestion and chat.

Egyptian mobile numbers (01 + 9 digits) become keyed HMAC tokens. A plain hash of an 11-digit
number can be brute-forced in minutes, so the key matters (05, section 2).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re

PHONE_RE = re.compile(r"(?<!\d)01[0125]\d{8}(?!\d)")
_DEV_KEY = "poc-dev-key-not-for-production"


def _key() -> bytes:
    return (os.environ.get("PII_HMAC_KEY") or _DEV_KEY).encode()


def phone_token(phone: str, key: bytes | None = None) -> str:
    digest = hmac.new(key or _key(), phone.encode(), hashlib.sha256).hexdigest()[:10]
    return f"[PHONE:{digest}]"


def scrub(text: str, key: bytes | None = None) -> tuple[str, int]:
    """Return the text with every phone replaced by its token, and how many were replaced."""
    count = 0

    def repl(m: re.Match) -> str:
        nonlocal count
        count += 1
        return phone_token(m.group(0), key)

    return PHONE_RE.sub(repl, text), count


def mask(text: str) -> str:
    return scrub(text)[0]
