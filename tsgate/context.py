"""Layer 2 - Context Preparation (FR-01, FR-02, NFR-01).

This is the only place AI input is assembled. The query is filtered to one case
ID, and the result is checked a second time before it is handed to the model.
If anything from another case slips in (for example from a buggy "similar
reports" index), the build fails and the attempt is logged.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .errors import CrossCaseAccessError, GateError
from .models import Evidence


@dataclass(frozen=True)
class ScopedContext:
    """Everything the AI is allowed to see for one request."""

    case_id: str
    request_id: str
    reporter_account: str
    reported_account: str
    category: str
    evidence: tuple

    def evidence_ids(self) -> list:
        return [e.evidence_id for e in self.evidence]

    def get(self, evidence_id: str) -> Optional[Evidence]:
        for e in self.evidence:
            if e.evidence_id == evidence_id:
                return e
        return None


class ContextPreparationService:
    def __init__(self, store, audit, retriever: Optional[Callable] = None):
        self._store = store
        self._audit = audit
        # Pluggable so tests can simulate a faulty "similar evidence" lookup.
        self._retrieve = retriever or store.evidence_for_case

    def build(self, actor, case_id: str, request_id: str) -> ScopedContext:
        row = self._store.get_case_row(case_id)
        if row is None:
            raise GateError(f"Unknown case '{case_id}'.")
        accounts = {row["reporter_account"], row["reported_account"]}
        items = list(self._retrieve(case_id))

        stray = [e.evidence_id for e in items
                 if e.case_id != case_id or e.account_id not in accounts]
        if stray:
            self._audit.append(
                "CROSS_CASE_BLOCKED", actor.actor_id, actor.role.value, case_id=case_id,
                detail={"request_id": request_id, "stray_evidence_ids": stray},
            )
            raise CrossCaseAccessError(
                f"Context for {case_id} contained evidence from another case: {stray}"
            )

        ctx = ScopedContext(
            case_id=case_id,
            request_id=request_id,
            reporter_account=row["reporter_account"],
            reported_account=row["reported_account"],
            category=row["category"],
            evidence=tuple(items),
        )
        self._audit.append(
            "CONTEXT_ASSEMBLED", actor.actor_id, actor.role.value, case_id=case_id,
            detail={"request_id": request_id, "evidence_ids": ctx.evidence_ids()},
        )
        return ctx

    def fetch_evidence(self, actor, case_id: str, evidence_id: str) -> Evidence:
        """Resolve one citation. Evidence from any other case is refused."""
        ev = self._store.get_evidence(evidence_id)
        if ev is None or ev.case_id != case_id:
            self._audit.append(
                "CROSS_CASE_BLOCKED", actor.actor_id, actor.role.value, case_id=case_id,
                detail={"evidence_id": evidence_id, "reason": "not part of this case"},
            )
            raise CrossCaseAccessError(
                f"Evidence '{evidence_id}' is not part of case '{case_id}'."
            )
        return ev
