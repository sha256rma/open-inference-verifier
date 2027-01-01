"""Masks secrets in whatever is shown on a page or kept in the cache.

Mechanisms score the stored text as it is, so masking never changes a reading.
"""
from __future__ import annotations

import json
import re
from typing import Any

MASK = "[redacted]"
DEPTH = 64  # How deep a structure is read. Whatever is nested deeper is masked whole.
TRIES = 64  # How many places in one text may fail to read as JSON before the rest is left as text.
REREADS = 8  # How many times the text's own length those failed tries may read between them.

# Each shape comes with a word it cannot match without, so text that lacks the word is not searched for it.
_SHAPES = [
    ("Bearer", re.compile(r"Bearer\s+[A-Za-z0-9._~+/\-=]+")),
    ("cashu", re.compile(r"cashu[AB][A-Za-z0-9_\-=+/]{16,}")),
    ("nsec1", re.compile(r"nsec1[a-z0-9]{20,}")),
    ("sk-", re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_\-]{20,}")),
    # What a coding session can print: a private key over many lines, and the tokens of services that programmers use.
    ("PRIVATE KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL)),
    ("gh", re.compile(r"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{36,}")),
    ("github_pat_", re.compile(r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{40,}")),
    ("AKIA", re.compile(r"(?<![A-Za-z0-9])AKIA[A-Z0-9]{16}(?![A-Za-z0-9])")),
    ("xox", re.compile(r"xox[abprs]-[A-Za-z0-9\-]{20,}")),
    ("AIza", re.compile(r"(?<![A-Za-z0-9])AIza[A-Za-z0-9_\-]{35}")),
    ("hf_", re.compile(r"(?<![A-Za-z0-9])hf_[A-Za-z0-9]{30,}")),
]
# A scheme word in any case and the credentials after it, where no header name stands in front. A
# run of letters that reads as a plain word is left alone, so prose that says "basic" or "bearer" stays whole.
_SCHEME = re.compile(r"(?<![A-Za-z0-9])(?:bearer|basic)[ \t]+([A-Za-z0-9._~+/\-]{16,}=*)", re.IGNORECASE)
_SCHEME_WORDS = ("earer", "EARER", "asic", "ASIC")  # One of these is in any text the rule can match as people write it.
_WORD = re.compile(r"[A-Za-z][a-z]*")
# Names that mark a value as secret whatever it holds. They are compared without case, "-" or "_".
_SECRET_NAMES = {
    "token", "accesstoken", "refreshtoken", "idtoken", "authtoken", "cashutoken", "xcashu", "apikey", "xapikey", "secret",
    "clientsecret", "mnemonic", "seed", "authorization", "proxyauthorization", "password", "nsec", "privatekey", "cookie",
    "setcookie",
}
# A "name": value pair as JSON writes it, where the value is a string or a bare number or word.
_PAIR = re.compile(r'"([A-Za-z][A-Za-z0-9_\-]{1,39})"(\s*:\s*)("(?:[^"\\]|\\.)*"|[^\s"{\[,}\]][^\s,}\]]*)')
# Where JSON that could hold something starts: an object with a first name, or a list with a first value.
_START = re.compile(r'\{[ \t\n\r]*"|\[[ \t\n\r]*(?:[\[{"\-\d]|true|false|null|NaN|Infinity)')
_DECODER = json.JSONDecoder()
# What follows an authorization header written out as text, in any case: a scheme word and its
# credentials, or credentials alone. A name in double quotes is JSON's way and is left to _PAIR.
_HEADER = re.compile(
    r"""(authorization'?[ \t]*[:=][ \t]*["']?)(?:[a-z][a-z0-9_\-]*[ \t]+)?[^\s"',;&\\<>()\[\]{}]+""", re.IGNORECASE)
# A key in a header line written out as text, under `api-key` or a longer name that ends so. A plain word after it is prose.
_KEY = re.compile(r"""(?<![A-Za-z0-9_\-])((?:[a-z]+-)*api-key'?[ \t]*:[ \t]*["']?)([^\s"',;&\\<>()\[\]{}]{8,})""", re.IGNORECASE)
# A cookie in such a line. Its pairs are masked up to the end of the line or the next quote.
_COOKIE = re.compile(r"""(?<![A-Za-z0-9_\-])((?:set-)?cookie'?[ \t]*:[ \t]*["']?)[^\s=;,"'<>]+=[^\r\n"'<>]*""", re.IGNORECASE)
# The user and password an address carries in front of its host.
_USER = re.compile(r"(://)[^/?#\s\"'<>]*@")
# A name=value pair as a query string, a cookie or a settings line writes it. The value is in
# quotes or runs to the next break. A value that is already masked is taken whole.
_SETTING = re.compile(
    r"(?<![A-Za-z0-9_\-])([A-Za-z][A-Za-z0-9_\-]{1,39})([ \t]*=[ \t]*)(" + re.escape(MASK)
    + r"""|"(?:[^"\\\n]|\\.)*"(?![^\s,;&)\]}])|'(?:[^'\\\n]|\\.)*'(?![^\s,;&)\]}])|[^\s=&;,"'<>()\[\]{}][^\s&;,"'<>()\[\]{}]*)""")


def _secret(name) -> bool:
    return re.sub(r"[-_]", "", str(name)).lower() in _SECRET_NAMES


def _scheme(match: re.Match) -> str:
    return match[0] if _WORD.fullmatch(match[1]) else MASK


def _key(match: re.Match) -> str:
    return match[0] if _WORD.fullmatch(match[2]) else match[1] + MASK


def _pair(match: re.Match) -> str:
    return f'"{match[1]}"{match[2]}"{MASK}"' if _secret(match[1]) else match[0]


def _setting(match: re.Match) -> str:
    if not _secret(match[1]):
        return match[0]
    quote = match[3][0] if match[3][0] in "\"'" else ""
    return f"{match[1]}{match[2]}{quote}{MASK}{quote}"


def _written(data) -> str:
    """A structure as JSON text, with each character written as it is wherever the text can still be sent that way."""
    text = json.dumps(data, ensure_ascii=False)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:  # Half of a character pair, which only its escape can carry.
        return json.dumps(data)
    return text


def _embedded(text: str, depth: int) -> str:
    """Text with every JSON object or list inside it redacted as the structure it holds.

    The JSON is written out again only where something in it was masked, so text with
    nothing to hide comes back as it was. A start that does not read as JSON is a failed
    try. The tries end after TRIES of them, or once they have read REREADS times the
    text's length between them, so text made to stall the reading costs little. They end
    at once where the text nests deeper than the parser can follow, since the next start
    inside it would fail the same way. What has not been read by then stays text.
    """
    pieces, done, position, tries, spare = [], 0, 0, TRIES, REREADS * len(text)
    while tries > 0 and spare >= 0 and (found := _START.search(text, position)) is not None:
        start = found.start()
        try:
            data, end = _DECODER.raw_decode(text, start)
        except RecursionError:
            break
        except ValueError as error:
            tries, spare, position = tries - 1, spare - (getattr(error, "pos", start) - start), start + 1
            continue
        cleaned = redact(data, depth - 1)
        if cleaned != data:
            pieces += [text[done:start], _written(cleaned)]
            done = end
        position = end
    return "".join(pieces) + text[done:] if pieces else text


def redact(value: Any, depth: int = DEPTH) -> Any:
    """Returns a copy of value with secrets replaced by MASK. It never raises.

    A secret is known by its shape, or by the name its value is kept under. The name counts
    in a structure and in text that holds JSON, so a structure can be redacted before or
    after it is written out as text. In text it also counts in a name=value pair. What
    follows an authorization, a key or a cookie header is masked, and so are the user and
    password that an address carries.

    A structure is read `depth` levels down, and JSON kept as text inside it counts as a
    level. Whatever is nested deeper is masked whole, so no input can use up the stack.
    """
    if isinstance(value, str):
        text = value
        for word, shape in _SHAPES:
            if word in text:
                text = shape.sub(MASK, text)
        if any(word in text for word in _SCHEME_WORDS):
            text = _SCHEME.sub(_scheme, text)
        if '"' in text:
            text = _embedded(_PAIR.sub(_pair, text), depth)
        # These come after the JSON is read, so nothing they change can keep it from being read.
        if ":" in text or "=" in text:
            low = text.lower()
            if "authorization" in low:
                text = _HEADER.sub(r"\1" + MASK, text)
            if "api-key" in low:
                text = _KEY.sub(_key, text)
            if "cookie" in low:
                text = _COOKIE.sub(r"\1" + MASK, text)
        if "@" in text:
            text = _USER.sub(r"\1" + MASK + "@", text)
        if "=" in text:
            text = _SETTING.sub(_setting, text)
        return text
    if isinstance(value, (dict, list, tuple)):
        if depth <= 0:
            return MASK
        if isinstance(value, dict):
            named = lambda name: redact(name, depth - 1) if isinstance(name, str) else name  # a name can be a secret itself
            return {named(k): MASK if _secret(k) else redact(v, depth - 1) for k, v in value.items()}
        return [redact(v, depth - 1) for v in value]
    return value
