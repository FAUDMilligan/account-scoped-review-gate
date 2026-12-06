"""SQLite-backed storage for cases, evidence and the audit log.

The prototype uses an in-memory database by default. Two database-level
backstops matter for the requirements:

* ``evidence.case_id`` and ``evidence.account_id`` are NOT NULL and non-empty
  (FR-02), so untagged evidence cannot be stored even if application code is wrong.
* ``audit_log`` has triggers that abort every UPDATE and DELETE (FR-08).
"""
from __future__ import annotations

import json
import sqlite3
import threading
from typing import Iterable, Optional

from .models import Evidence

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    case_id          TEXT PRIMARY KEY CHECK (case_id <> ''),
    reporter_account TEXT NOT NULL CHECK (reporter_account <> ''),
    reported_account TEXT NOT NULL CHECK (reported_account <> ''),
    reporter_name    TEXT NOT NULL,
    reported_name    TEXT NOT NULL,
    category         TEXT NOT NULL,
    opened_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence (
    evidence_id TEXT PRIMARY KEY,
    case_id     TEXT NOT NULL CHECK (case_id <> '') REFERENCES cases(case_id),
    account_id  TEXT NOT NULL CHECK (account_id <> ''),
    kind        TEXT NOT NULL,
    content     TEXT NOT NULL,
    facts       TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_case ON evidence(case_id);

CREATE TABLE IF NOT EXISTS audit_log (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    case_id     TEXT,
    actor_id    TEXT NOT NULL,
    actor_role  TEXT NOT NULL,
    event_type  TEXT NOT NULL,
    disposition TEXT,
    detail      TEXT NOT NULL,
    prev_hash   TEXT NOT NULL,
    entry_hash  TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
"""


def _row_to_evidence(row) -> Evidence:
    return Evidence(
        evidence_id=row["evidence_id"],
        case_id=row["case_id"],
        account_id=row["account_id"],
        kind=row["kind"],
        content=row["content"],
        facts=json.loads(row["facts"]),
        created_at=row["created_at"],
    )


class Store:
    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.lock = threading.RLock()

    # ---- cases -----------------------------------------------------------
    def insert_case(self, case_id, reporter_account, reported_account,
                    reporter_name, reported_name, category, opened_at) -> None:
        with self.lock:
            self.conn.execute(
                "INSERT INTO cases VALUES (?,?,?,?,?,?,?)",
                (case_id, reporter_account, reported_account,
                 reporter_name, reported_name, category, opened_at),
            )
            self.conn.commit()

    def get_case_row(self, case_id: str) -> Optional[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(
                "SELECT * FROM cases WHERE case_id = ?", (case_id,)
            ).fetchone()

    def case_ids(self) -> list:
        with self.lock:
            return [r["case_id"] for r in
                    self.conn.execute("SELECT case_id FROM cases ORDER BY case_id")]

    # ---- evidence --------------------------------------------------------
    def insert_evidence(self, ev: Evidence) -> None:
        with self.lock:
            self.conn.execute(
                "INSERT INTO evidence VALUES (?,?,?,?,?,?,?)",
                (ev.evidence_id, ev.case_id, ev.account_id, ev.kind, ev.content,
                 json.dumps(ev.facts, sort_keys=True), ev.created_at),
            )
            self.conn.commit()

    def next_evidence_number(self, case_id: str) -> int:
        with self.lock:
            n = self.conn.execute(
                "SELECT COUNT(*) FROM evidence WHERE case_id = ?", (case_id,)
            ).fetchone()[0]
        return n + 1

    def evidence_for_case(self, case_id: str) -> list:
        """The ONLY query used to build AI context: filtered by case_id."""
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM evidence WHERE case_id = ? ORDER BY rowid", (case_id,)
            ).fetchall()
        return [_row_to_evidence(r) for r in rows]

    def get_evidence(self, evidence_id: str) -> Optional[Evidence]:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM evidence WHERE evidence_id = ?", (evidence_id,)
            ).fetchone()
        return _row_to_evidence(row) if row else None

    # ---- data about OTHER cases, used only by the trusted checker --------
    def other_case_identifiers(self, case_id: str) -> set:
        """Account IDs, screen names and evidence IDs that belong to other cases."""
        ids: set = set()
        with self.lock:
            for r in self.conn.execute(
                "SELECT reporter_account, reported_account, reporter_name, reported_name "
                "FROM cases WHERE case_id <> ?", (case_id,)
            ):
                ids.update(v.lower() for v in r)
            for r in self.conn.execute(
                "SELECT evidence_id FROM evidence WHERE case_id <> ?", (case_id,)
            ):
                ids.add(r["evidence_id"].lower())
        return ids

    def own_case_identifiers(self, case_id: str) -> set:
        ids: set = set()
        with self.lock:
            row = self.conn.execute(
                "SELECT reporter_account, reported_account, reporter_name, reported_name "
                "FROM cases WHERE case_id = ?", (case_id,)
            ).fetchone()
            if row:
                ids.update(v.lower() for v in row)
            for r in self.conn.execute(
                "SELECT evidence_id FROM evidence WHERE case_id = ?", (case_id,)
            ):
                ids.add(r["evidence_id"].lower())
        return ids

    def other_case_texts(self, case_id: str) -> Iterable[str]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT content FROM evidence WHERE case_id <> ?", (case_id,)
            ).fetchall()
        return [r["content"] for r in rows]
