"""Layer 1 - Information Intake (FR-02).

Every piece of evidence is tagged with a case ID and an account ID when it is
written. Evidence with a missing tag, an unknown case, an account that is not
part of that case, or an unknown kind is refused and the refusal is logged.
"""
from __future__ import annotations

from typing import Optional

from .errors import TaggingError
from .models import CASE_CATEGORIES, EVIDENCE_KINDS, Evidence, utcnow_iso


class ReportIntakeService:
    def __init__(self, store, audit, authz):
        self._store = store
        self._audit = audit
        self._authz = authz

    def open_case(self, actor, case_id, reporter_account, reported_account,
                  reporter_name, reported_name, category) -> None:
        self._authz.require(actor, "open_case", case_id)
        if not case_id or not reporter_account or not reported_account:
            raise TaggingError("A case needs a case ID and both account IDs.")
        if reporter_account == reported_account:
            raise TaggingError("Reporter and reported account must be different.")
        if category not in CASE_CATEGORIES:
            raise TaggingError(f"Unknown report category '{category}'.")
        if self._store.get_case_row(case_id):
            raise TaggingError(f"Case '{case_id}' already exists.")
        self._store.insert_case(case_id, reporter_account, reported_account,
                                reporter_name, reported_name, category, utcnow_iso())
        self._audit.append(
            "CASE_OPENED", actor.actor_id, actor.role.value, case_id=case_id,
            detail={"category": category},
        )

    def add_evidence(self, actor, case_id: Optional[str], account_id: Optional[str],
                     kind: str, content: str, facts: Optional[dict] = None) -> Evidence:
        self._authz.require(actor, "add_evidence", case_id)
        try:
            self._validate_tags(case_id, account_id, kind, content)
        except TaggingError as exc:
            self._audit.append(
                "EVIDENCE_REJECTED", actor.actor_id, actor.role.value,
                case_id=case_id or None,
                detail={"reason": str(exc), "account_id": account_id, "kind": kind},
            )
            raise
        with self._store.lock:
            n = self._store.next_evidence_number(case_id)
            ev = Evidence(
                evidence_id=f"{case_id}:E{n:02d}",
                case_id=case_id,
                account_id=account_id,
                kind=kind,
                content=content,
                facts=dict(facts or {}),
                created_at=utcnow_iso(),
            )
            self._store.insert_evidence(ev)
        self._audit.append(
            "EVIDENCE_ADDED", actor.actor_id, actor.role.value, case_id=case_id,
            detail={"evidence_id": ev.evidence_id, "account_id": account_id, "kind": kind},
        )
        return ev

    def _validate_tags(self, case_id, account_id, kind, content) -> None:
        if not case_id:
            raise TaggingError("Evidence must carry a case ID.")
        if not account_id:
            raise TaggingError("Evidence must carry an account ID.")
        row = self._store.get_case_row(case_id)
        if row is None:
            raise TaggingError(f"Unknown case '{case_id}'.")
        if account_id not in (row["reporter_account"], row["reported_account"]):
            raise TaggingError(
                f"Account '{account_id}' is not part of case '{case_id}'."
            )
        if kind not in EVIDENCE_KINDS:
            raise TaggingError(f"Unknown evidence kind '{kind}'.")
        if not isinstance(content, str) or not content.strip():
            raise TaggingError("Evidence content cannot be empty.")
