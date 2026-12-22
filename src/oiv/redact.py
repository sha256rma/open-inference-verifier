"""Masks secrets before anything is shown. Applied to every value read from a data folder."""
from __future__ import annotations

import re
from typing import Any

MASK = "[redacted]"

_SHAPES = [
    re.compile(r"cashu[AB][A-Za-z0-9_\-=+/]{16,}"),
    re.compile(r"nsec1[a-z0-9]{20,}"),
    re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{20,}"),
]
_BEARER = re.compile(r"Bearer\s+[A-Za-z0-9._~+/\-=]+")
_SECRET_FIELDS = {
    "token", "access_token", "refresh_token", "cashu_token", "api_key", "apikey", "secret",
    "client_secret", "mnemonic", "seed", "authorization", "password", "nsec", "private_key",
}


def redact(value: Any) -> Any:
    """Returns a copy of value with secrets replaced by MASK."""
    if isinstance(value, str):
        text = _BEARER.sub(MASK, value)
        for shape in _SHAPES:
            text = shape.sub(MASK, text)
        return text
    if isinstance(value, dict):
        return {k: MASK if str(k).lower() in _SECRET_FIELDS else redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value
