"""One saved answer with everything that was kept for it.

Every string that came from a data folder is masked here before a template sees it.
"""
from __future__ import annotations

import json
import math

from oiv.sessions.probe_runs import places
from oiv.studio.words import excerpt, number, shown, when

SHOWN_TOKENS = 6
LABELS = {
    "ts": "Sent at", "t": "Test", "q": "Prompt", "status": "HTTP status", "s": "Seconds to respond", "a": "Response",
    "fin": "Finish reason", "pt": "Prompt tokens", "ct": "Response tokens", "rt": "Reasoning tokens",
    "msat": "Cost in millisats", "cost": "Cost in dollars", "model": "Model reported", "prov": "Provider reported",
    "fp": "System fingerprint", "id": "Response id", "r": "Reasoning text", "lp": "Token probabilities", "err": "Error",
}


def _plain(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def probability_bars(lp) -> list[dict]:
    """The probabilities a host returned, per answer token, as percentages. What is not in
    the shape the format gives is left out, the way the mechanisms leave it out."""
    out = []
    for chosen, value, listed in places(lp):
        listed = listed or ({chosen: value} if value is not None else {})
        options = [{"token": token, "percent": 100 * math.exp(min(nats, 0.0)), "chosen": token == chosen, "nats": nats}
                   for token, nats in listed.items()]
        out.append({"chosen": chosen, "options": options})
    return out


def fields(record: dict) -> list[dict]:
    """Every field a record holds, in the order it was saved, under its stored name."""
    rows = []
    for key, value in record.items():
        name = shown(str(key))
        if key == "lp" and isinstance(value, list):
            # Tokens are counted and never listed here, since in a row they can spell out what is masked elsewhere.
            text = raw = f"{len(value)} response tokens with probabilities"
        elif key == "ts" and isinstance(value, (int, float)) and not isinstance(value, bool):
            text, raw = when(value) or _plain(value), _plain(value)  # one that no calendar holds stands as it was stored
        else:
            text = shown(value, str(key))
            raw = excerpt(text, 60)
            if value is None:
                text = "Not recorded"
        rows.append({"key": name, "label": LABELS.get(key, name), "value": text, "raw": raw,
                     "long": isinstance(value, str) and (len(value) > 80 or "\n" in value)})
    return rows


def _table(row: dict | None) -> list[tuple[str, str]]:
    return [(shown(str(key)), shown(value, str(key))) for key, value in (row or {}).items() if value is not None]


def _token(text: str) -> str:
    """A token made visible: spaces and line breaks would otherwise vanish on the page."""
    return shown(text).replace(" ", "\u2423").replace("\n", "\u21b5")


def turn_view(turn, record: dict, lifecycle: dict | None, has_proxy: bool) -> dict:
    """What the page of one answer shows."""
    settings = ", ".join(f"{shown(key).replace('_', ' ')} {shown(value, key)}" for key, value in (turn.settings or {}).items())
    proxy = None
    if lifecycle:
        proxy = {
            "request": _table(lifecycle.get("request")), "usage": _table(lifecycle.get("usage")),
            "attempts": [_table(a) for a in lifecycle.get("attempts", [])], "events": [_table(e) for e in lifecycle.get("events", [])],
        }
    listed = probability_bars(record.get("lp"))
    # Tokens are masked one at a time, which misses a secret cut across several of them. So the
    # answer they spell is tried whole first, and if anything in it is masked the list is left out.
    spelled = "".join(str(b["chosen"]) for b in listed)
    hidden = shown(spelled) != spelled
    bars = [] if hidden else [
        {"chosen": _token(b["chosen"]),
         "options": [{"token": _token(o["token"]), "percent": o["percent"], "shown": f"{o['percent']:.1f}%", "chosen": o["chosen"]}
                     for o in b["options"]]}
        for b in listed]
    return {
        "number": number(turn.index + 1), "ok": turn.ok, "status": turn.status, "question": shown(turn.question or ""),
        "test": shown(turn.test or ""), "prompt": shown(turn.prompt) if turn.prompt else "", "settings": settings,
        "answer": shown(turn.answer or "") if turn.ok else "", "error": shown(turn.error or "") if not turn.ok else "",
        "reasoning": shown(turn.reasoning) if turn.reasoning else "",
        "bars": bars[:SHOWN_TOKENS], "more_bars": bars[SHOWN_TOKENS:], "bars_hidden": hidden, "tokens": number(len(listed)),
        "fields": fields(record), "proxy": proxy, "has_proxy": has_proxy,
    }
