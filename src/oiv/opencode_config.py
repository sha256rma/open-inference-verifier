"""Points OpenCode at this program, and back again.

OpenCode reads its config from a folder of its own and picks a change up within a few
seconds. One setting is changed here, the address its calls to OpenRouter go to. The rest of
the file stays as it is, and what stood there before comes back on the way out. A file that
cannot be read as plain JSON is left alone, since writing it again would lose its comments.
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

NAMES = ("opencode.jsonc", "opencode.json")  # the first one wins where both are there
SCHEMA = "https://opencode.ai/config.json"
NEW, OLD = ("providers", "openrouter", "settings"), ("provider", "openrouter", "options")  # two ways to write the same setting
KEY = "baseURL"


class ByHand(ValueError):
    """A file this program does not change. It says what has to be added to it."""

    def __init__(self, path: Path, lines: str):
        super().__init__(f"{path} holds comments or something else that would be lost, so it was left alone.")
        self.path, self.lines = path, lines


@dataclass(frozen=True)
class State:
    """Where OpenCode sends its calls to OpenRouter."""
    kind: str  # "straight" to the router, "here", "elsewhere" or "unreadable"
    address: str = ""
    path: Path | None = None


def folder() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "opencode"


def _file() -> Path:
    """The file to look at and to change, or the one to make."""
    return next((folder() / name for name in NAMES if (folder() / name).is_file()), folder() / NAMES[1])


def _place(data: dict) -> tuple[str, ...]:
    """The way this file writes the setting. A file with the newer block has its older one ignored."""
    return OLD if "provider" in data and "providers" not in data else NEW


def _read(path: Path) -> dict | None:
    """The file as a table with tables where the setting goes, or None when it is something else."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    inner = data
    for name in _place(data) if isinstance(data, dict) else ():
        if not isinstance(inner, dict):
            break
        inner = inner.get(name, {})
    return data if isinstance(data, dict) and isinstance(inner, dict) else None


def _address(data: dict) -> str | None:
    for name in _place(data):
        data = data.get(name, {})
    return data.get(KEY)


def state(address: str) -> State:
    path = _file()
    if not path.is_file():
        return State("straight")
    data = _read(path)
    if data is None:
        return State("unreadable", path=path)
    found = _address(data)
    return State("straight", path=path) if not found else State("here" if found == address else "elsewhere", str(found), path)


def _write(path: Path, data: dict) -> None:
    """The file appears whole or not at all, since OpenCode drops one it cannot parse and then calls the router directly."""
    path = path.resolve()  # a link stays a link, and the file it leads to is changed
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, made = tempfile.mkstemp(prefix=".opencode-", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.chmod(made, path.stat().st_mode & 0o777 if path.exists() else 0o600)
        json.loads(Path(made).read_text(encoding="utf-8"))
        os.replace(made, path)
    except BaseException:
        Path(made).unlink(missing_ok=True)
        raise


def connect(address: str) -> dict | None:
    """Has OpenCode send its calls to `address`. What `disconnect` needs later comes back, or None when it was so already."""
    path, made = _file(), False
    if path.is_file():
        data = _read(path)
        if data is None:
            raise ByHand(path, json.dumps({NEW[0]: {NEW[1]: {NEW[2]: {KEY: address}}}}, indent=2))
    else:
        data, made = {"$schema": SCHEMA}, True
    before = _address(data)
    if before == address:
        return None
    inner = data
    for name in _place(data):
        inner = inner.setdefault(name, {})
    inner[KEY] = address
    _write(path, data)
    return {"address": address, "path": str(path), "made": made, "before": before}


def disconnect(address: str, kept: dict | None) -> None:
    """Brings back what stood there before. An address that is not this program's is left alone."""
    path = Path((kept or {}).get("path") or _file())
    data = _read(path) if path.is_file() else None
    if data is None or _address(data) != address:
        return
    place = _place(data)
    chain = [data]
    for name in place:
        chain.append(chain[-1][name])
    if (kept or {}).get("before"):
        chain[-1][KEY] = kept["before"]
    else:
        del chain[-1][KEY]
        for outer, name in reversed(list(zip(chain, place))):  # what is empty now was only made to hold the address
            if not outer[name]:
                del outer[name]
    if (kept or {}).get("made") and set(data) <= {"$schema"}:
        path.unlink()
    else:
        _write(path, data)


def put_back(home, address: str) -> bool:
    """Has OpenCode call the router directly again, or whatever it called before it was connected. False when it was not connected."""
    kept = home.settings().get("opencode")
    kept = kept if isinstance(kept, dict) else {}
    then = kept.get("address")  # the studio may have had another port when OpenCode was connected
    there = next((one for one in (then, address) if one and state(one).kind == "here"), None)
    if there:
        disconnect(there, kept if there == then else None)
    home.set("opencode", None)
    return there is not None


def at_the_end(address: str) -> str:
    """What to know when the studio stops while OpenCode still sends its calls there, or nothing."""
    if state(address).kind != "here":
        return ""
    return ("OpenCode still sends its calls to this studio, so it cannot reach OpenRouter while the studio is off.\n"
            "Start the studio again, or run  uv run oiv disconnect")
