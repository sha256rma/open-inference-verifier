"""A local cache, so readings are computed once. One SQLite file with one table.

Every value is saved under a fingerprint of what it was computed from. A value whose
fingerprint no longer matches is treated as absent and computed again.

The cache holds summaries of private sessions, so its file is readable by its owner
alone, a folder made for it is private too, and a row that is dropped or replaced is
wiped from the file.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._lock = threading.Lock()
        try:
            self._db = self._open()
        except sqlite3.DatabaseError:
            self.path.unlink(missing_ok=True)
            self._db = self._open()

    def _open(self) -> sqlite3.Connection:
        self.path.touch(mode=0o600, exist_ok=True)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
        db = sqlite3.connect(self.path, check_same_thread=False)
        db.execute("PRAGMA secure_delete = ON")
        db.execute("CREATE TABLE IF NOT EXISTS kept (kind TEXT, key TEXT, fingerprint TEXT, value TEXT, PRIMARY KEY (kind, key))")
        db.commit()
        return db

    def get(self, kind: str, key: str, fingerprint: str):
        with self._lock:
            row = self._db.execute("SELECT fingerprint, value FROM kept WHERE kind = ? AND key = ?", (kind, key)).fetchone()
        return json.loads(row[1]) if row and row[0] == fingerprint else None

    def keys(self, kind: str) -> list[str]:
        with self._lock:
            return [row[0] for row in self._db.execute("SELECT key FROM kept WHERE kind = ? ORDER BY key", (kind,))]

    def drop(self, kind: str, key: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM kept WHERE kind = ? AND key = ?", (kind, key))
            self._db.commit()

    def put(self, kind: str, key: str, fingerprint: str, value) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO kept (kind, key, fingerprint, value) VALUES (?, ?, ?, ?)",
                             (kind, key, fingerprint, json.dumps(value)))
            self._db.commit()
