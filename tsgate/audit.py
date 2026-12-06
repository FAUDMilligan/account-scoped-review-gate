"""Append-only, hash-chained audit log (FR-10, NFR-04).

Two layers protect the log:

1. SQLite triggers abort any UPDATE or DELETE (see ``store.SCHEMA``).
2. Every entry stores the hash of the previous entry, so if someone with direct
   database access drops the triggers and edits a row anyway, ``verify_chain``
   detects it. The prototype therefore provides tamper-*evidence*; a production
   system would also write to write-once storage.

This class deliberately has no update or delete method.
"""
from __future__ import annotations

import hashlib
import json
from typing import Optional

from .models import utcnow_iso

GENESIS = "0" * 64


def _entry_hash(prev_hash, ts, case_id, actor_id, actor_role, event_type,
                disposition, detail_json) -> str:
    payload = "\x1f".join(
        [prev_hash, ts, case_id or "", actor_id, actor_role, event_type,
         disposition or "", detail_json]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, store):
        self._store = store

    def append(self, event_type: str, actor_id: str, actor_role: str,
               case_id: Optional[str] = None, disposition: Optional[str] = None,
               detail: Optional[dict] = None) -> int:
        detail_json = json.dumps(detail or {}, sort_keys=True, default=str)
        ts = utcnow_iso()
        with self._store.lock:
            row = self._store.conn.execute(
                "SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev = row["entry_hash"] if row else GENESIS
            h = _entry_hash(prev, ts, case_id, actor_id, actor_role, event_type,
                            disposition, detail_json)
            cur = self._store.conn.execute(
                "INSERT INTO audit_log (ts, case_id, actor_id, actor_role, event_type, "
                "disposition, detail, prev_hash, entry_hash) VALUES (?,?,?,?,?,?,?,?,?)",
                (ts, case_id, actor_id, actor_role, event_type, disposition,
                 detail_json, prev, h),
            )
            self._store.conn.commit()
            return cur.lastrowid

    def entries(self, case_id: Optional[str] = None) -> list:
        with self._store.lock:
            if case_id is None:
                rows = self._store.conn.execute(
                    "SELECT * FROM audit_log ORDER BY seq"
                ).fetchall()
            else:
                rows = self._store.conn.execute(
                    "SELECT * FROM audit_log WHERE case_id = ? ORDER BY seq", (case_id,)
                ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["detail"] = json.loads(d["detail"])
            out.append(d)
        return out

    def verify_chain(self) -> tuple:
        """Return (True, None) if intact, else (False, first_bad_seq)."""
        with self._store.lock:
            rows = self._store.conn.execute(
                "SELECT * FROM audit_log ORDER BY seq"
            ).fetchall()
        prev = GENESIS
        for r in rows:
            expected = _entry_hash(
                prev, r["ts"], r["case_id"], r["actor_id"], r["actor_role"],
                r["event_type"], r["disposition"], r["detail"],
            )
            if r["prev_hash"] != prev or r["entry_hash"] != expected:
                return False, r["seq"]
            prev = r["entry_hash"]
        return True, None

    def count(self) -> int:
        with self._store.lock:
            return self._store.conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
