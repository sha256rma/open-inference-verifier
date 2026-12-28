"""The folder that holds what a person makes in the studio.

The config points at data that is already there and the cache holds what can be worked out
again. This folder holds the rest, such as references that were built here, reports, API
keys and the choices made in the studio. All of it is readable by its owner alone.

    settings.json   what was chosen in the studio
    keys/           API keys, one file each
    questions/      question sets
    references/     references built here, in the form of spec/reference.md
    sources/        references fetched from other trusted sources
    runs/           answers hosts gave to questions sent from here, in the form of spec/probe-runs.md
    reports/        one file for each report
    authentications/  responses somebody sent for an authentication, one file for each request
    receipts/       one line for each call that went through the live gate
    prices/         the router's public list of hosts and prices, as last read
    .program-*/     where a program of the config works, gone as soon as it ends
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

DEFAULT = "~/.local/share/oiv"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}")
KEY_LENGTH = 4096


class HomeError(RuntimeError):
    """Something in the folder could not be read or written. The message is one line for a reader."""


def write_private(path: Path, text: str) -> None:
    """Writes a file its owner alone can read. It is there in full or not at all."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, made = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")  # mkstemp makes it with mode 0600
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(made, path)
    except BaseException:
        Path(made).unlink(missing_ok=True)
        raise


class Home:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(os.path.expanduser(str(path or DEFAULT)))
        self._lock = threading.Lock()

    def __repr__(self) -> str:
        return f"Home({str(self.path)!r})"

    def place(self, kind: str, name: str | None = None) -> Path:
        """A folder in here, or one thing in it. A name that could lead anywhere else is refused."""
        if name is None:
            return self.path / kind
        if not _NAME.fullmatch(name):
            raise HomeError("a name here may hold letters, digits, dots, underscores and hyphens, and starts with a letter or a digit")
        return self.path / kind / name

    def named(self, kind: str, text: str) -> Path:
        """The file kept about something with a name of its own, such as a model. A few letters of a hash keep names apart that
        would read the same as a file name."""
        plain = re.sub(r"[^A-Za-z0-9.]+", "-", text).strip("-.")[:80] or "unnamed"
        return self.place(kind, f"{plain}-{hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest()[:8]}.json")

    def write(self, path: Path, text: str) -> None:
        with self._told(path, "written"):
            self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_private(path, text)

    def remove(self, path: Path) -> None:
        """Deletes a file, or a folder with all it holds. One that is gone already is fine."""
        with self._told(path, "deleted"):
            shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)

    @contextmanager
    def _told(self, path: Path, done: str):
        """Turns what the system says of a file into one line for a reader."""
        try:
            yield
        except OSError as error:
            raise HomeError(f"{path} could not be {done} ({error.strerror or error}). "
                            f"The studio keeps its data in {self.path}, so make that a folder you can write to") from None

    # settings ---------------------------------------------------------------------------
    def settings(self) -> dict:
        try:
            kept = json.loads((self.path / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return kept if isinstance(kept, dict) else {}

    def set(self, name: str, value) -> None:
        """Keeps one setting. None forgets it."""
        with self._lock:
            path = self.path / "settings.json"
            kept = self.settings()
            if not kept and path.is_file():
                try:
                    readable = isinstance(json.loads(path.read_text(encoding="utf-8")), dict)
                except (OSError, ValueError):
                    readable = False
                if not readable:  # somebody may want to see what was in it
                    with self._told(path, "put aside"):
                        path.replace(path.with_name(f"settings-unreadable-{int(time.time())}.json"))
            kept[name] = value
            self.write(path, json.dumps({k: v for k, v in kept.items() if v is not None}, indent=2, sort_keys=True) + "\n")

    # keys -------------------------------------------------------------------------------
    def key(self, name: str) -> str | None:
        try:
            return self.place("keys", name).read_text(encoding="utf-8").strip() or None
        except (OSError, UnicodeDecodeError):
            return None

    def has_key(self, name: str) -> bool:
        return self.key(name) is not None

    def key_end(self, name: str) -> str | None:
        """The last four characters, so that a person can tell which key it is."""
        key = self.key(name)
        return key[-4:] if key and len(key) >= 12 else None

    def save_key(self, name: str, key: str) -> None:
        path, key = self.place("keys", name), key.strip()
        if not key:
            raise HomeError("the key is empty")
        if len(key) > KEY_LENGTH or not key.isascii() or not key.isprintable() or " " in key:
            raise HomeError("that does not look like an API key. A key is one word without spaces")
        self.write(path, key + "\n")

    def forget_key(self, name: str) -> None:
        self.remove(self.place("keys", name))
