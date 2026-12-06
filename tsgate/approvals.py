"""Approval registry: the single source of truth for "was this approved?".

Only the workflow engine writes to it (when a human approves or modifies a
draft). The enforcement sink checks it again before changing an account, so
building an ``ApprovalRecord`` by hand elsewhere in the code has no effect.
"""
from __future__ import annotations

import itertools
import threading
from typing import Optional

from .models import Action, ApprovalRecord


class ApprovalRegistry:
    def __init__(self):
        self._records: dict = {}
        self._lock = threading.Lock()
        self._counter = itertools.count(1)

    def new_id(self, prefix: str = "APR") -> str:
        with self._lock:
            return f"{prefix}-{next(self._counter):04d}"

    def add(self, record: ApprovalRecord) -> None:
        with self._lock:
            self._records[record.approval_id] = record

    def get(self, approval_id: str) -> Optional[ApprovalRecord]:
        with self._lock:
            return self._records.get(approval_id)

    def verify(self, case_id: str, approval_id: Optional[str], action: Action) -> bool:
        rec = self.get(approval_id) if approval_id else None
        return bool(rec and rec.case_id == case_id and rec.final_action == action
                    and not rec.superseded)

    def supersede_case(self, case_id: str) -> None:
        with self._lock:
            for rec in self._records.values():
                if rec.case_id == case_id:
                    rec.superseded = True
