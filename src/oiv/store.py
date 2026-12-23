"""A local cache, so readings are computed once. One SQLite file with one table.

Every value is saved under a fingerprint of what it was computed from. A value whose
fingerprint no longer matches is treated as absent and computed again.

The cache holds summaries of private sessions, so its file is readable by its owner
alone, a folder made for it is private too, and a row that is dropped or replaced is
wiped from the file.

Two copies of the program can share the file. A copy that finds it held by another for
longer than WAIT seconds stops with one line that says so, and the file is left alone.

A file that is not a database, or one that sqlite finds damaged, is started over, since
everything in it can be worked out again. sqlite finds damage when it reaches it, which can
be at any read or write, so that is where the file is started over. A kept value that no
longer reads is treated as absent. Any other trouble with the file stops the program with
one line that names the file and gives sqlite's own words.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path

WAIT = 5.0  # Seconds to wait for another copy of the program that is in the middle of a write.
BUSY = (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
DAMAGED = (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT)  # a file that is no database, and one whose pages no longer hold together


class CacheError(RuntimeError):
    """The cache file cannot be used. The message is one line that names the file and says why."""


class CacheBusy(CacheError):
    """Another copy of the program holds the cache file."""


def _code(error: Exception) -> int:
    """sqlite's number for what went wrong, without the detail it keeps in the higher bits."""
    return (getattr(error, "sqlite_errorcode", None) or 0) & 0xFF


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                self._db = self._open()
            except sqlite3.DatabaseError as error:
                if _code(error) not in DAMAGED:
                    raise
                self._db = self._start_over()
        except (sqlite3.Error, OSError) as error:
            raise self._refusal(error) from None

    def _refusal(self, error: Exception) -> CacheError:
        """What went wrong with the file, as the one line a person reads."""
        if _code(error) in BUSY:
            return CacheBusy(f"Another copy of the program is using the cache at {self.path}. "
                             "Close that copy, or wait until it is done, and start again.")
        words = error.strerror if isinstance(error, OSError) and error.strerror else " ".join(str(error).split())
        return CacheError(f"The cache at {self.path} could not be used ({words}). Mend that and start again, or delete "
                          "the file, since everything in it can be worked out again.")

    def _start_over(self) -> sqlite3.Connection:
        """An empty cache in place of a file that is not a database or is damaged."""
        self.path.unlink(missing_ok=True)
        return self._open()

    def _work(self, work):
        """One read or write. Damage that sqlite meets here starts the file over, and the work
        is done on the empty one. Anything else it refuses is said in one line."""
        with self._lock:
            try:
                try:
                    return work(self._db)
                except sqlite3.DatabaseError as error:
                    if _code(error) not in DAMAGED:
                        raise
                    self._db.close()
                    self._db = self._start_over()
                    return work(self._db)
            except (sqlite3.Error, OSError) as error:
                try:
                    self._db.rollback()  # nothing half written stays behind, and no hold on the file that keeps another copy out
                except sqlite3.Error:
                    pass
                raise self._refusal(error) from None

    def _open(self) -> sqlite3.Connection:
        self.path.touch(mode=0o600, exist_ok=True)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
        db = sqlite3.connect(self.path, timeout=WAIT, check_same_thread=False)
        db.execute("PRAGMA secure_delete = ON")
        db.execute("CREATE TABLE IF NOT EXISTS kept (kind TEXT, key TEXT, fingerprint TEXT, value TEXT, PRIMARY KEY (kind, key))")
        db.commit()
        return db

    def get(self, kind: str, key: str, fingerprint: str):
        # The value comes as bytes, so one that no longer reads as text is found here, where it can be passed over.
        row = self._work(lambda db: db.execute(
            "SELECT fingerprint, CAST(value AS BLOB) FROM kept WHERE kind = ? AND key = ?", (kind, key)).fetchone())
        if not row or row[0] != fingerprint:
            return None
        try:
            return json.loads(row[1])
        except ValueError:
            return None  # damage that sqlite does not notice. The value is worked out again and written over

    def keys(self, kind: str) -> list[str]:
        return self._work(lambda db: [row[0] for row in db.execute("SELECT key FROM kept WHERE kind = ? ORDER BY key", (kind,))])

    def drop(self, kind: str, key: str) -> None:
        def work(db) -> None:
            db.execute("DELETE FROM kept WHERE kind = ? AND key = ?", (kind, key))
            db.commit()

        self._work(work)

    def put(self, kind: str, key: str, fingerprint: str, value) -> None:
        packed = json.dumps(value)

        def work(db) -> None:
            db.execute("INSERT OR REPLACE INTO kept (kind, key, fingerprint, value) VALUES (?, ?, ?, ?)", (kind, key, fingerprint, packed))
            db.commit()

        self._work(work)
