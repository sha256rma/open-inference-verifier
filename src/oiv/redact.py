"""Masks secrets before anything is shown. Applied to every value read from a data folder."""
from __future__ import annotations

import json
import re
from typing import Any

MASK = "[redacted]"

_SHAPES = [
    re.compile(r"cashu[AB][A-Za-z0-9_\-=+/]{16,}"),
    re.compile(r"nsec1[a-z0-9]{20,}"),
    re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{20,}"),
]
_BEARER = re.compile(r"Bearer\s+[A-Za-z0-9._~+/\-=]+")
# Names that mark a value as secret whatever it holds. They are compared without case, "-" or "_".
_SECRET_NAMES = {
    "token", "accesstoken", "refreshtoken", "idtoken", "authtoken", "cashutoken", "xcashu", "apikey", "xapikey", "secret",
    "clientsecret", "mnemonic", "seed", "authorization", "proxyauthorization", "password", "nsec", "privatekey", "cookie",
    "setcookie",
}
# A "name": value pair as JSON writes it, where the value is a string or a bare number or word.
_PAIR = re.compile(r'"([A-Za-z][A-Za-z0-9_\-]{1,39})"(\s*:\s*)("(?:[^"\\]|\\.)*"|[^\s"{\[,}\]][^\s,}\]]*)')


def _secret(name) -> bool:
    return re.sub(r"[-_]", "", str(name)).lower() in _SECRET_NAMES


def _pair(match: re.Match) -> str:
    return f'"{match[1]}"{match[2]}"{MASK}"' if _secret(match[1]) else match[0]


def _whole(text: str) -> str:
    """Text that is one JSON object or list, with any structure kept under a secret's name masked."""
    if text.lstrip()[:1] not in ("{", "["):
        return text
    try:
        data = json.loads(text)
    except ValueError:
        return text
    cleaned = redact(data)
    return text if cleaned == data else json.dumps(cleaned, ensure_ascii=False)


def redact(value: Any) -> Any:
    """Returns a copy of value with secrets replaced by MASK.

    A secret is known by its shape, or by the name its value is kept under. The name counts
    in a structure and in text that holds JSON, so a structure can be redacted before or
    after it is written out as text.
    """
    if isinstance(value, str):
        text = _BEARER.sub(MASK, value)
        for shape in _SHAPES:
            text = shape.sub(MASK, text)
        return _whole(_PAIR.sub(_pair, text)) if '"' in text else text
    if isinstance(value, dict):
        return {k: MASK if _secret(k) else redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value
