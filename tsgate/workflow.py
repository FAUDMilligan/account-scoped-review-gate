"""Layer 5 - Human Review: the Review Workflow Engine (FR-05..FR-07, NFR-05).

One state machine drives every case. A draft - flagged or not - always lands in
PENDING_REVIEW, and the only way out toward execution is a logged human
decision. Nothing in this module calls the AI to decide anything.

    SUBMITTED -> CONTEXT_ASSEMBLED -> AI_DRAFTED -> CHECKED -> PENDING_REVIEW
    PENDING_REVIEW -> APPROVED | MODIFIED | REJECTED | ESCALATED
    ESCALATED -> POLICY_DECISION -> PENDING_REVIEW
    APPROVED | MODIFIED -> EXECUTED -> CLOSED | CONTEXT_ASSEMBLED (new evidence withdraws the approval)
    REJECTED -> CONTEXT_ASSEMBLED (re-triage) | CLOSED
"""
from __future__ import annotations

import time
from typing import Optional

from . import escalation
from .errors import (
    AcknowledgementRequired, EscalationRequired, GateError, InvalidTransition,
)
from .models import (
    Action, ApprovalRecord, Case, CaseState, Disposition, FlagCode, PolicyDecision,
    PolicyDecisionType, utcnow_iso,
)

S = CaseState
TRANSITIONS = {
    S.SUBMITTED: {S.CONTEXT_ASSEMBLED},
    S.CONTEXT_ASSEMBLED: {S.AI_DRAFTED},
    S.AI_DRAFTED: {S.CHECKED},
    S.CHECKED: {S.PENDING_REVIEW},
    S.PENDING_REVIEW: {S.APPROVED, S.MODIFIED, S.REJECTED, S.ESCALATED, S.CONTEXT_ASSEMBLED},
    S.ESCALATED: {S.POLICY_DECISION},
    S.POLICY_DECISION: {S.PENDING_REVIEW},
    S.APPROVED: {S.EXECUTED, S.CONTEXT_ASSEMBLED},   # re-triage withdraws the approval
    S.MODIFIED: {S.EXECUTED, S.CONTEXT_ASSEMBLED},
    S.REJECTED: {S.CONTEXT_ASSEMBLED, S.CLOSED},
    S.EXECUTED: {S.CLOSED},
    S.CLOSED: set(),
}

_SEVERITY_RANK = {"high": 2, "warning": 1, "info": 0}


class ReviewWorkflowEngine:
    def __init__(self, store, audit, authz, context_service, assistant, checker,
                 registry, executor, notifications, monotonic=time.monotonic):
        self._store = store
        self._audit = audit
        self._authz = authz
        self._context = context_service
        self._assistant = assistant
        self._checker = checker
        self._registry = registry
        self._executor = executor
        self._notifications = notifications
        self._now = monotonic
        self._cases: dict = {}

    # ---- helpers -------------------------------------------------------------
    def register_case(self, case_id: str) -> Case:
        row = self._store.get_case_row(case_id)
        if row is None:
            raise GateError(f"Unknown case '{case_id}'.")
        case = Case(case_id=case_id, reporter_account=row["reporter_account"],
                    reported_account=row["reported_account"], category=row["category"],
                    opened_at=row["opened_at"])
        self._cases[case_id] = case
        return case

    def _case(self, case_id: str) -> Case:
        try:
            return self._cases[case_id]
        except KeyError:
            raise GateError(f"Unknown case '{case_id}'.") from None

    def _transition(self, case: Case, new: CaseState, actor, **detail) -> None:
        if new not in TRANSITIONS[case.state]:
            raise InvalidTransition(
                f"Case {case.case_id} cannot go from {case.state.value} to {new.value}.")
        old = case.state
        case.state = new
        self._audit.append("STATE_CHANGE", actor.actor_id, actor.role.value,
                           case_id=case.case_id,
                           detail={"from": old.value, "to": new.value, **detail})

    def _blocked(self, actor, case: Case, reason: str, **extra) -> None:
        self._audit.append("DECISION_BLOCKED", actor.actor_id, actor.role.value,
                           case_id=case.case_id, detail={"reason": reason, **extra})

    # ---- read access -----------------------------------------------------------
    def get_case(self, actor, case_id: str) -> Case:
        self._authz.require(actor, "view_case", case_id)
        return self._case(case_id)

    def list_cases(self, actor) -> list:
        self._authz.require(actor, "view_queue")
        return [self._cases[c] for c in sorted(self._cases)]

    def review_queue(self, actor, flag_code: Optional[FlagCode] = None) -> list:
        """Pending cases in one view, most urgent first (FR-10)."""
        self._authz.require(actor, "view_queue")
        wanted = {S.PENDING_REVIEW} if actor.role.value == "analyst" else {S.ESCALATED, S.PENDING_REVIEW}
        items = []
        for case in self._cases.values():
            if case.state not in wanted:
                continue
            if flag_code and not any(f.code == flag_code for f in case.flags):
                continue
            rank = max([_SEVERITY_RANK[f.severity] for f in case.flags] or [0])
            if case.high_stakes:
                rank = 3
            items.append({
                "case_id": case.case_id,
                "state": case.state.value,
                "category": case.category,
                "severity_rank": rank,
                "flag_codes": sorted({f.code.value for f in case.flags}),
                "escalation": [r.code for r in case.escalation_reasons],
                "waiting_seconds": max(0.0, self._now() - case.pending_since),
            })
        items.sort(key=lambda i: (-i["severity_rank"], -i["waiting_seconds"], i["case_id"]))
        return items

    # ---- triage (layers 2-4) -------------------------------------------------------
    def request_triage(self, actor, case_id: str) -> Case:
        self._authz.require(actor, "request_triage", case_id)
        case = self._case(case_id)
        if case.state not in (S.SUBMITTED, S.PENDING_REVIEW, S.REJECTED, S.APPROVED, S.MODIFIED):
            raise InvalidTransition(
                f"Case {case_id} is {case.state.value}; a new AI draft can only be requested "
                "before execution.")
        retriage = case.state != S.SUBMITTED
        request_id = f"{case_id}-R{len(case.draft_history) + (1 if case.draft else 0) + 1}"

        if retriage:
            # Anything approved on the old draft no longer applies to new evidence.
            self._registry.supersede_case(case_id)
            for d in case.policy_decisions:
                d.superseded = True
            if case.draft:
                case.draft_history.append(case.draft)
            self._audit.append("RETRIAGE_REQUESTED", actor.actor_id, actor.role.value,
                               case_id=case_id, detail={"request_id": request_id})

        ctx = self._context.build(actor, case_id, request_id)  # may raise CrossCaseAccessError
        self._transition(case, S.CONTEXT_ASSEMBLED, actor)
        draft = self._assistant.draft(actor, ctx)
        self._transition(case, S.AI_DRAFTED, actor)
        flags = self._checker.check(draft, ctx)
        self._transition(case, S.CHECKED, actor,
                         flags=sorted({f.code.value for f in flags}))
        reasons = escalation.detect(ctx, draft, flags)

        case.draft, case.flags, case.escalation_reasons = draft, flags, reasons
        if reasons:
            self._audit.append("ESCALATION_REQUIRED", actor.actor_id, actor.role.value,
                               case_id=case_id,
                               detail={"reasons": [r.code for r in reasons]})
        self._transition(case, S.PENDING_REVIEW, actor)
        case.pending_since = self._now()
        return case

    # ---- analyst decision --------------------------------------------------------------
    def decide(self, actor, case_id: str, disposition: Disposition,
               final_action: Optional[Action] = None, note: str = "",
               acknowledge_flags: bool = False) -> Optional[ApprovalRecord]:
        self._authz.require(actor, "decide", case_id)
        case = self._case(case_id)
        disposition = Disposition(disposition)
        if case.state != S.PENDING_REVIEW:
            raise InvalidTransition(f"Case {case_id} is {case.state.value}, not pending review.")
        if disposition == Disposition.ESCALATE:
            self.escalate(actor, case_id, note)
            return None

        note = (note or "").strip()
        if disposition in (Disposition.MODIFY, Disposition.REJECT) and not note:
            raise GateError("Add a short note explaining your decision.")
        flagged = any(f.severity in ("warning", "high") for f in case.flags)
        if disposition in (Disposition.APPROVE, Disposition.MODIFY) and flagged \
                and not acknowledge_flags:
            self._blocked(actor, case, "flags not acknowledged")
            raise AcknowledgementRequired(
                "This draft has flags. Confirm that you read them before approving.")

        review_seconds = round(self._now() - case.pending_since, 3)
        ai_action = case.draft.recommended_action if case.draft else None

        if disposition == Disposition.REJECT:
            self._transition(case, S.REJECTED, actor)
            self._audit.append("DECISION", actor.actor_id, actor.role.value, case_id=case_id,
                               disposition="reject",
                               detail={"ai_original_action": ai_action.value if ai_action else None,
                                       "note": note, "review_seconds": review_seconds})
            return None

        if disposition == Disposition.APPROVE:
            if case.draft is None or case.draft.status != "ok" or ai_action is None:
                raise GateError("There is no AI recommendation to approve. "
                                "Use 'modify' and choose an action yourself.")
            final = ai_action
        else:
            if final_action is None:
                raise GateError("Choose the action to take.")
            final = Action(final_action)

        ok, reason, decision_id = escalation.policy_authorization(case, final)
        if not ok:
            self._blocked(actor, case, reason, attempted_action=final.value)
            raise EscalationRequired(reason)

        record = ApprovalRecord(
            approval_id=self._registry.new_id("APR"), case_id=case_id,
            approver_id=actor.actor_id, approver_role=actor.role.value,
            disposition=disposition, final_action=final, ai_original_action=ai_action,
            note=note, ts=utcnow_iso(), policy_decision_id=decision_id,
            review_seconds=review_seconds)
        self._registry.add(record)
        case.approvals.append(record)
        self._transition(case, S.APPROVED if disposition == Disposition.APPROVE else S.MODIFIED,
                         actor)
        self._audit.append(
            "DECISION", actor.actor_id, actor.role.value, case_id=case_id,
            disposition=disposition.value,
            detail={"approval_id": record.approval_id, "final_action": final.value,
                    "ai_original_action": ai_action.value if ai_action else None,
                    "policy_decision_id": decision_id, "note": note,
                    "flags_acknowledged": bool(flagged and acknowledge_flags),
                    "review_seconds": review_seconds})
        return record

    # ---- escalation ----------------------------------------------------------------
    def escalate(self, actor, case_id: str, note: str = "") -> None:
        self._authz.require(actor, "escalate", case_id)
        case = self._case(case_id)
        if case.state != S.PENDING_REVIEW:
            raise InvalidTransition(f"Case {case_id} is {case.state.value}, not pending review.")
        note = (note or "").strip()
        if not note:
            raise GateError("Add a short note explaining why you are escalating.")
        if not case.high_stakes:
            case.manually_escalated = True
        self._transition(case, S.ESCALATED, actor)
        self._audit.append("DECISION", actor.actor_id, actor.role.value, case_id=case_id,
                           disposition="escalate",
                           detail={"note": note,
                                   "reasons": [r.code for r in case.escalation_reasons]})
        self._notifications.send("policy_lead", "escalation",
                                 f"Case {case_id} needs your decision.", case_id,
                                 {"reasons": [r.code for r in case.escalation_reasons]})

    def policy_decide(self, actor, case_id: str, decision: PolicyDecisionType,
                      final_action: Optional[Action] = None, note: str = "") -> PolicyDecision:
        self._authz.require(actor, "policy_decide", case_id)
        case = self._case(case_id)
        if case.state != S.ESCALATED:
            raise InvalidTransition(f"Case {case_id} is {case.state.value}, not escalated.")
        decision = PolicyDecisionType(decision)
        note = (note or "").strip()
        if not note:
            raise GateError("Add a short note explaining the decision.")
        final = None
        if decision in (PolicyDecisionType.APPROVE, PolicyDecisionType.MODIFY):
            if final_action is None:
                if decision == PolicyDecisionType.APPROVE and case.draft and case.draft.recommended_action:
                    final_action = case.draft.recommended_action
                else:
                    raise GateError("Choose the action you are approving.")
            final = Action(final_action)

        pd = PolicyDecision(decision_id=self._registry.new_id("POL"), case_id=case_id,
                            lead_id=actor.actor_id, decision=decision, final_action=final,
                            note=note, ts=utcnow_iso())
        case.policy_decisions.append(pd)
        case.escalated_once = True
        self._transition(case, S.POLICY_DECISION, actor)
        self._audit.append("POLICY_DECISION", actor.actor_id, actor.role.value, case_id=case_id,
                           disposition=decision.value,
                           detail={"decision_id": pd.decision_id,
                                   "final_action": final.value if final else None, "note": note})
        self._transition(case, S.PENDING_REVIEW, actor)
        case.pending_since = self._now()
        self._notifications.send("analyst_queue", "policy_decision_returned",
                                 f"Policy Lead decided on case {case_id}.", case_id)
        return pd

    # ---- execution ---------------------------------------------------------------------
    def execute(self, actor, case_id: str) -> Action:
        case = self._case(case_id)
        evidence_ids = [e.evidence_id for e in self._store.evidence_for_case(case_id)]
        action = self._executor.run(actor, case, evidence_ids)  # raises ReviewRequired
        self._transition(case, S.EXECUTED, actor, action=action.value)
        case.executed_action = action
        self._transition(case, S.CLOSED, actor)
        return action

    def close_without_action(self, actor, case_id: str, note: str = "") -> None:
        """After a rejection the analyst may close the case; nothing is executed."""
        self._authz.require(actor, "decide", case_id)
        case = self._case(case_id)
        self._transition(case, S.CLOSED, actor, note=note)
