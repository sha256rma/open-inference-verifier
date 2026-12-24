"""Puts this program between OpenCode and the router, and takes it out again.

OpenCode loads every folder under `plugins` in its config folder, and notices within a few
seconds when one is added or deleted. Connecting copies a small plugin there, with the
studio's address in a file beside it. The plugin has OpenCode send its calls to OpenRouter
through the studio. Nothing is written into the person's own config, so a config with
comments is no problem, and disconnecting is deleting that one folder.

An older version wrote the address into `opencode.json`. Such an address is still found and
taken out, and what stood there before comes back.
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from oiv import shipped

NAME = "oiv"  # the plugin's folder under OpenCode's plugins
PARTS = ("tui.js", "server.js")  # the one that changes where calls go comes last
KEPT = "oiv.json"  # the studio's address, beside them
NOTE = "Written by Open Inference Verifier. Run oiv disconnect opencode to take this folder away."
NAMES = ("opencode.jsonc", "opencode.json")  # the first one wins where both are there
NEW, OLD = ("providers", "openrouter", "settings"), ("provider", "openrouter", "options")  # two ways to write the same setting
KEY = "baseURL"


class ByHand(ValueError):
    """A config with comments, which an older version of this program left to the person. Nothing raises it any more."""


@dataclass(frozen=True)
class State:
    """Where OpenCode sends its calls to OpenRouter."""
    kind: str  # "straight" to the router, "here", "elsewhere" or "unreadable"
    address: str = ""
    path: Path | None = None  # the file the address is in or would be written to


def folder() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "opencode"


def plugin() -> Path:
    return folder() / "plugins" / NAME


def source() -> Path:
    """The plugin as it ships with this program."""
    return shipped.place("integrations/opencode")


# the plugin -------------------------------------------------------------------------------
def _installed() -> str | None:
    """The address the plugin in OpenCode's folder holds, or None when this program has no plugin there."""
    try:
        kept = json.loads((plugin() / KEPT).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return str(kept.get("address") or "") if isinstance(kept, dict) and (plugin() / PARTS[-1]).is_file() else None


def _put(path: Path, text: str) -> None:
    """A file appears whole or not at all, and one that says the same already is left alone, so OpenCode loads nothing twice."""
    if path.is_file() and path.read_bytes() == text.encode("utf-8"):
        return
    handle, made = tempfile.mkstemp(prefix=".oiv-", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(made, path)
    except BaseException:
        Path(made).unlink(missing_ok=True)
        raise


def connect(address: str) -> None:
    """Has OpenCode send its calls to `address`, by a plugin in its config folder. A second call changes nothing."""
    target = plugin()
    if target.exists() and not (target / KEPT).is_file():
        raise OSError(errno.EEXIST, f"{target} is there already and was not made by this program")
    parts = {name: (source() / name).read_text(encoding="utf-8") for name in PARTS}
    target.mkdir(parents=True, exist_ok=True)
    _put(target / KEPT, json.dumps({"address": address, "note": NOTE}, indent=2) + "\n")
    for name, text in parts.items():
        _put(target / name, text)


def refresh(address: str) -> None:
    """Brings the plugin up to date where OpenCode is connected to this studio, since a newer version of this program may bring a newer one."""
    try:
        if state(address).kind == "here":
            connect(address)
    except OSError:
        pass  # the copy that is there goes on working


def _take_out() -> bool:
    """Deletes the plugin, and the folder around it when nothing else is in it. False when this program had none there."""
    target = plugin()
    if not (target / KEPT).is_file():
        return False
    shutil.rmtree(target)
    try:
        target.parent.rmdir()
    except OSError:
        pass  # other plugins of the person are in it
    return True


def state(address: str) -> State:
    there = _installed()
    if there is not None:
        return State("here" if there == address else "elsewhere", there, plugin() / KEPT)
    written = _written(address)
    return written if written.kind == "here" else State(written.kind, written.address, plugin() / KEPT)


def put_back(home, address: str) -> bool:
    """Has OpenCode call the router directly again, or whatever it called before it was connected. False when it was not connected."""
    taken = _take_out()
    kept = home.settings().get("opencode")
    kept = kept if isinstance(kept, dict) else {}
    then = kept.get("address")  # the studio may have had another port when an older version connected OpenCode
    there = next((one for one in (then, address) if one and _written(one).kind == "here"), None)
    if there:
        disconnect(there, kept if there == then else None)
    home.set("opencode", None)
    return taken or there is not None


def at_the_end(address: str) -> str:
    """What to know when the studio stops while OpenCode still sends its calls there, or nothing."""
    if state(address).kind != "here":
        return ""
    return ("OpenCode still sends its calls to OpenRouter through this studio. While the studio is off, OpenCode says so and sends nothing.\n"
            "Start it again with  oiv studio  or take it out with  oiv disconnect opencode")


# what an older version wrote into the config ------------------------------------------------
def _file() -> Path:
    """The config OpenCode reads, or the one it would read."""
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


def _written(address: str) -> State:
    """Where the config sends OpenCode's calls. The plugin, where there is one, has the last word over it."""
    path = _file()
    if not path.is_file():
        return State("straight")
    data = _read(path)
    if data is None:
        return State("unreadable", path=path)
    found = _address(data)
    return State("straight", path=path) if not found else State("here" if found == address else "elsewhere", str(found), path)


def _write(path: Path, data: dict) -> None:
    """The file appears whole or not at all, since OpenCode drops one it cannot parse."""
    path = path.resolve()  # a link stays a link, and the file it leads to is changed
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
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


def disconnect(address: str, kept: dict | None) -> None:
    """Takes an address of an older version out of the config and brings back what stood there before. Another address is left alone."""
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
