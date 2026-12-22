"""A local cache, so readings are computed once. One SQLite file with one table.

Every value is saved under a fingerprint of what it was computed from. A value whose
fingerprint no longer matches is treated as absent and computed again.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        try:
            self._db = self._open()
        except sqlite3.DatabaseError:
            self.path.unlink(missing_ok=True)
            self._db = self._open()

    def _open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, check_same_thread=False)
        db.execute("CREATE TABLE IF NOT EXISTS kept (kind TEXT, key TEXT, fingerprint TEXT, value TEXT, PRIMARY KEY (kind, key))")
        db.commit()
        return db

    def get(self, kind: str, key: str, fingerprint: str):
        with self._lock:
            row = self._db.execute("SELECT fingerprint, value FROM kept WHERE kind = ? AND key = ?", (kind, key)).fetchone()
        return json.loads(row[1]) if row and row[0] == fingerprint else None

    def put(self, kind: str, key: str, fingerprint: str, value) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO kept (kind, key, fingerprint, value) VALUES (?, ?, ?, ?)",
                             (kind, key, fingerprint, json.dumps(value)))
            self._db.commit()
