"""Hot models. Which open models many people want, and what our own tests found for them. For the owner alone.

Another program writes one file a day. This page reads the files when somebody opens it, and it shows a
number that is missing as missing, with the reason the file gives.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import FastAPI, Request

from oiv import market
from oiv.studio import words
from oiv.studio.core import Studio

BACK = ("/models", "Hot models")
PARTS = {"demand": ("Demand", "How many hosts offer it, and how often people download it."),
         "incentive": ("Saving", "What a host saves with a 4-bit copy, at the usual price."),
         "feasibility": ("Fit", "How many graphics cards we need to run the real model ourselves.")}
COPIES = {"4bit": "4-bit copy", "8bit": "8-bit copy", "smaller": "Smaller model", "hidden_prompt": "Hidden prompt", "abliterated": "Abliterated copy", "thinking_off": "Thinking off"}


def _dollars(value) -> str:
    return f"${value:,.2f}"


def _counts(value) -> str:
    """How many offers state each precision, the most frequent first. One host can have more than one offer."""
    if not isinstance(value, dict):
        return words.shown(str(value))
    stated = sorted(((name, count) for name, count in value.items() if name != "unknown"), key=lambda one: -one[1])
    rest = [f"{value['unknown']} not stated"] if value.get("unknown") else []
    return ", ".join([f"{count} {words.shown(name).upper()}" for name, count in stated] + rest)


# What each number means, by the name the files give it, and how it reads.
NUMBERS = {
    "providers": ("Hosts that offer it", None), "downloads_30d_maker_repos": ("Downloads in 30 days", None), "openrouter_requests": ("Requests", None),
    "median_output_usd_per_m": ("Price of a million tokens out", _dollars), "official_bits_per_param": ("Bits for each weight", lambda value: f"{value:g}"),
    "saving_4bit_usd_per_m": ("Saved on each million by a 4-bit copy", _dollars), "official_size_gb": ("Size of the real model", lambda value: f"{value:,.1f} GB"),
    "smallest_maker_repo_gb": ("Smallest file of its maker", lambda value: f"{value:,.1f} GB"), "h100s_for_official": ("H100 cards for the real model", None),
    "declared_quantization": ("Precision stated for each offer", _counts), "median_input_usd_per_m": ("Price of a million tokens in", _dollars),
    "reasoning_default_on": ("Thinks first unless told not to", lambda value: "Yes" if value is True else "No" if value is False else words.shown(str(value))),
    "hf_likes": ("Likes on Hugging Face", None), "hf_trending": ("Trending score on Hugging Face", None),
}


def _amount(value) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return words.shown(str(value))
    return f"{value:,}" if isinstance(value, int) else f"{value:,g}"


def fact(name: str, held) -> dict:
    """One number of a day file, in words. One that is missing keeps the reason, and no reader can take it for a zero."""
    label, way = NUMBERS.get(name, (words.shown(name).replace("_", " ").capitalize(), None))
    held = held if isinstance(held, dict) else {"value": held}
    value = held.get("value")
    if value is None:
        return {"name": label, "text": "", "why": words.shown(str(held.get("why") or "the file gives no reason")), "files": []}
    try:
        text = (way or _amount)(value)
    except (TypeError, ValueError):
        text = words.shown(str(value))
    return {"name": label, "text": text, "why": "", "files": [words.shown(str(file)) for file in held.get("from") or []]}


def _named(one: dict) -> dict:
    """The name of a model and of its maker, which the files write as one, as in "Lamp: Oil 7B"."""
    maker, _, name = words.shown(one["name"]).strip().partition(": ")
    return {"name": name, "maker": maker} if maker and name else {"name": maker, "maker": words.shown(str(one.get("maker") or ""))}


def _score(value) -> str:
    return f"{value:g}" if isinstance(value, (int, float)) else ""


def _date(text) -> str:
    try:
        return words.day(datetime.fromisoformat(str(text)).timestamp()).rsplit(" ", 1)[0]
    except ValueError:
        return words.shown(str(text or ""))


def row(one: dict, move: int | None, new: bool, test: dict) -> dict:
    """One model on its line of the table."""
    get = lambda part, name: fact(name, (one[part].get("parts") or {}).get(name))
    return {
        "id": one["id"], **_named(one), "rank": one.get("rank") or "", "score": _score(one.get("score")),
        "move": "new" if new else f"up {move}" if move and move > 0 else f"down {-move}" if move else "", "parts": [_score(one[part].get("value")) for part in PARTS],
        "hosts": get("demand", "providers"), "price": get("incentive", "median_output_usd_per_m"), "stated": fact("declared_quantization", one["context"].get("declared_quantization")),
        "tested": _date(test["last_run"]) if test.get("last_run") else "", "plan": words.shown(str(test.get("plan") or "")),
    }


def card(one: dict, test: dict) -> dict:
    """One model with every number of the day and what our own tests found."""
    copies, honest = test.get("copies") if isinstance(test.get("copies"), dict) else {}, test.get("honest_called_fake")
    found = [{"name": COPIES.get(name, words.shown(name)), "text": f"{_amount(copy['median_responses'])} responses" if isinstance(copy, dict) and copy.get("median_responses") is not None else "",
              "tries": f"{_amount(copy['n_auth'])} tries" if isinstance(copy, dict) and copy.get("n_auth") else ""} for name, copy in copies.items()]
    rate = honest if isinstance(honest, dict) and all(isinstance(honest.get(key), (int, float)) for key in ("rate", "upper95")) else None
    return {
        **_named(one), "id": words.shown(one["id"]), "score": _score(one.get("score")), "rank": one.get("rank") or "", "why_cut": words.shown(str(one.get("cut_reason") or "")),
        "parts": [{"name": name, "what": what, "value": _score(one[part].get("value")), "facts": [fact(*held) for held in one[part]["parts"].items()]} for part, (name, what) in PARTS.items()],
        "context": [fact(*held) for held in one["context"].items()],
        "tests": {"date": _date(test["last_run"]) if test.get("last_run") else "", "copies": found, "report": words.shown(str(test.get("report") or "")), "plan": words.shown(str(test.get("plan") or "")),
                  "honest": f"{100 * rate['rate']:g}%, at most {100 * rate['upper95']:.3g}%" if rate else ""} if test else None,
    }


def add(app: FastAPI, studio: Studio) -> None:
    def tests() -> tuple[dict, str]:
        try:
            return market.tested(studio.models), ""
        except market.MarketError as error:
            return {}, str(error)

    @app.get("/models")
    def every(request: Request, day: str = ""):
        _, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        days = market.days(studio.models) if studio.models else []
        found, trouble, rows, left = None, "", [], []
        if days:
            (ours, trouble) = tests()
            try:
                found = market.load(studio.models, day or days[0])
            except market.MarketError as error:
                trouble = str(error)
            else:
                moved = market.moves(studio.models, found.day)
                rows = [row(one, moved.get(one["id"]), bool(moved) and moved.get(one["id"]) is None, ours.get(one["id"], {})) for one in found.rows]
                left = [{"id": one["id"], **_named(one), "why": words.shown(str(one.get("cut_reason") or ""))} for one in found.cut]
        return studio.page(request, "models.html", place="models", title="Hot models", folder=words.short_path(studio.models) if studio.models else "",
                           config=words.short_path(studio.config_path), days=[{"day": one, "name": _date(one)} for one in days], chosen=found.day if found else day, rows=rows, left=left,
                           trouble=trouble, parts=[(name, what) for name, what in PARTS.values()], read=_read(found) if found else None)

    @app.get("/models/{id:path}")
    def one(request: Request, id: str, day: str = ""):
        _, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        days = market.days(studio.models) if studio.models else []
        try:
            found = market.load(studio.models, day or days[0]) if days else None
        except market.MarketError:
            found = None
        model = next((one for one in found.rows + found.cut if one["id"] == id), None) if found else None
        if model is None:
            return studio.not_found(request, "model", BACK)
        ours, trouble = tests()
        return studio.page(request, "model.html", place="models", title=_named(model)["name"], m=card(model, ours.get(id, {})), read=_read(found), trouble=trouble,
                           back=f"/models?day={found.day}" if day else "/models")


def _read(day: market.Day) -> dict:
    """When the day was read, from how many sources, and by which rule."""
    try:
        at = words.minute(datetime.fromisoformat(day.at).timestamp())
    except ValueError:
        at = _date(day.day)
    return {"at": at, "sources": words.plural(day.read, "source"), "failed": words.plural(day.failed, "source") if day.failed else "",
            "rule": words.shown(str(day.method.get("rule") or "")), "terms": words.shown(str(day.method.get("terms_and_pace") or "")), "version": words.shown(str(day.method.get("version") or ""))}
