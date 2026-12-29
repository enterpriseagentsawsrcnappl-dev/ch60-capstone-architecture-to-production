"""Document store. MemoryStore for tests and demos; PostgresStore for the compose stack.

One table, `records(kind, id, data jsonb)`, keeps the project small. The PRD data model is
expressed as record kinds: account, article, ticket, message.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Protocol


class Store(Protocol):
    def put(self, kind: str, record: dict[str, Any]) -> dict[str, Any]: ...
    def get(self, kind: str, record_id: str) -> dict[str, Any] | None: ...
    def list(self, kind: str) -> list[dict[str, Any]]: ...
    def delete(self, kind: str, record_id: str) -> None: ...


class MemoryStore:
    def __init__(self) -> None:
        self._data: dict[tuple[str, str], dict[str, Any]] = {}

    def put(self, kind: str, record: dict[str, Any]) -> dict[str, Any]:
        rec = dict(record)
        rec.setdefault("id", str(uuid.uuid4()))
        self._data[(kind, rec["id"])] = rec
        return dict(rec)

    def get(self, kind: str, record_id: str) -> dict[str, Any] | None:
        rec = self._data.get((kind, record_id))
        return dict(rec) if rec else None

    def list(self, kind: str) -> list[dict[str, Any]]:
        return [dict(v) for (k, _), v in self._data.items() if k == kind]

    def delete(self, kind: str, record_id: str) -> None:
        self._data.pop((kind, record_id), None)


class PostgresStore:  # pragma: no cover (exercised by the compose check)
    """Stores records as JSONB. Creates its table on first use."""

    def __init__(self, database_url: str) -> None:
        import psycopg

        self._conn = psycopg.connect(database_url, autocommit=True)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS records ("
            " kind text NOT NULL, id text NOT NULL, data jsonb NOT NULL,"
            " created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (kind, id))"
        )

    def put(self, kind: str, record: dict[str, Any]) -> dict[str, Any]:
        rec = dict(record)
        rec.setdefault("id", str(uuid.uuid4()))
        self._conn.execute(
            "INSERT INTO records (kind, id, data) VALUES (%s, %s, %s::jsonb) "
            "ON CONFLICT (kind, id) DO UPDATE SET data = EXCLUDED.data",
            (kind, rec["id"], json.dumps(rec)),
        )
        return rec

    def get(self, kind: str, record_id: str) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT data FROM records WHERE kind = %s AND id = %s", (kind, record_id)).fetchone()
        return row[0] if row else None

    def list(self, kind: str) -> list[dict[str, Any]]:
        return [r[0] for r in self._conn.execute("SELECT data FROM records WHERE kind = %s ORDER BY created_at", (kind,)).fetchall()]

    def delete(self, kind: str, record_id: str) -> None:
        self._conn.execute("DELETE FROM records WHERE kind = %s AND id = %s", (kind, record_id))


def build_store(database_url: str | None) -> Store:
    return PostgresStore(database_url) if database_url else MemoryStore()
