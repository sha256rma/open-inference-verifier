"""Read-only lookups in the lifecycle database a Routstr daemon keeps on this machine.

Only four tables are ever read, and only the columns named here. The database also
holds wallet material in other tables, which this module has no way to reach.
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

WAIT = 5.0  # Seconds to wait for the daemon when it is in the middle of a write.

_WANTED = {
    "requests": ["request_id", "method", "path", "requested_model_id", "stream", "mode", "started_at", "ended_at",
                 "duration_ms", "outcome", "http_status", "final_base_url", "attempt_count", "retry_count",
                 "failover_count", "provider_count", "error_type", "error_code", "error_message", "upstream_response_id"],
    "request_attempts": ["attempt_id", "request_id", "ordinal", "kind", "base_url", "model_id", "model_path", "started_at",
                         "headers_received_at", "ended_at", "http_status", "outcome", "failure_phase", "error_type",
                         "error_code", "error_message", "upstream_response_id"],
    "request_events": ["event_id", "request_id", "attempt_id", "sequence", "timestamp", "type", "base_url", "data"],
    "usage_tracking": ["id", "timestamp", "model_id", "base_url", "request_id", "cost", "sats_cost", "prompt_tokens",
                       "completion_tokens", "total_tokens", "provider", "upstream_response_id", "base_msats",
                       "input_msats", "output_msats", "total_msats", "total_usd", "remaining_balance_msats", "attestation"],
}


class ProxyDb:
    def __init__(self, path: Path | None):
        self._connection = None
        self._lock = threading.Lock()
        self._columns: dict[str, list[str]] = {}
        if path is None or not Path(path).exists():
            return
        self._connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False, timeout=WAIT)
        self._connection.row_factory = sqlite3.Row
        try:
            for table, wanted in _WANTED.items():
                present = {row["name"] for row in self._connection.execute(f"PRAGMA table_info({table})")}
                self._columns[table] = [c for c in wanted if c in present]
        except sqlite3.Error:  # not a database, or held by its daemon: the caller says so, and nothing is left open
            self._connection.close()
            self._connection = None
            raise

    def _select(self, table: str, column: str, values: list[str], order: str = "") -> list[dict]:
        columns = self._columns.get(table)
        if not columns or column not in columns or not values:
            return []
        marks = ",".join("?" * len(values))
        sql = f"SELECT {', '.join(columns)} FROM {table} WHERE {column} IN ({marks}) {order}"
        return [dict(row) for row in self._connection.execute(sql, values)]

    def lifecycle(self, response_ids: list[str]) -> dict[str, dict]:
        """What the daemon recorded for each response id: its request, attempts, events and usage."""
        ids = [i for i in response_ids if i]
        if self._connection is None or not ids:
            return {}
        with self._lock:
            requests = self._select("requests", "upstream_response_id", ids)
            request_ids = [r["request_id"] for r in requests]
            attempts = self._select("request_attempts", "request_id", request_ids, "ORDER BY ordinal")
            events = self._select("request_events", "request_id", request_ids, "ORDER BY sequence")
            usage = self._select("usage_tracking", "upstream_response_id", ids)
        out = {}
        for request in requests:
            rid = request["request_id"]
            out[request["upstream_response_id"]] = {
                "request": request,
                "attempts": [a for a in attempts if a["request_id"] == rid],
                "events": [e for e in events if e["request_id"] == rid],
                "usage": next((u for u in usage if u["upstream_response_id"] == request["upstream_response_id"]), None),
            }
        return out
