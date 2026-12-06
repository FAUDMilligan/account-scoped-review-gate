"""Layer 6 - Result Production (FR-11, NFR-05) and the simulated platform systems.

``SimulatedAccountSystem`` stands in for the dating platform's existing account
service. It is the *sink*: it verifies the approval record itself, so even a
caller that bypasses the executor cannot change an account without one.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import plain
from .errors import ReviewRequired
from .escalation import policy_authorization
from .models import Action, Case, CaseState

_STATUS = {
    Action.WARN: "warned",
    Action.SUSPEND_7D: "suspended_7d",
    Action.BAN: "banned",
}


@dataclass
class Notification:
    to: str
    kind: str
    text: str
    case_id: str
    payload: dict = field(default_factory=dict)


class NotificationService:
    """Collects outgoing notices in memory (nothing is actually sent)."""

    def __init__(self, audit, registry):
        self._audit = audit
        self._registry = registry
        self.outbox: list = []

    def send(self, to: str, kind: str, text: str, case_id: str, payload=None) -> None:
        self.outbox.append(Notification(to, kind, text, case_id, payload or {}))
        self._audit.append("NOTIFICATION_QUEUED", "notification_service", "system",
                           case_id=case_id, detail={"to": to, "kind": kind})

    def disclose_to_law_enforcement(self, case_id: str, evidence_ids: list, approval_id: str) -> None:
        """External disclosure. Only possible with a matching referral approval."""
        if not self._registry.verify(case_id, approval_id, Action.REFER_LE):
            self._audit.append("EXECUTION_BLOCKED", "notification_service", "system",
                               case_id=case_id,
                               detail={"reason": "disclosure without matching approval",
                                       "approval_id": approval_id})
            raise ReviewRequired("External disclosure needs a matching approved referral.")
        self.send("law_enforcement", "referral_package",
                  "Referral package for this case only.", case_id,
                  {"evidence_ids": list(evidence_ids), "approval_id": approval_id})


class SimulatedAccountSystem:
    def __init__(self, audit, registry):
        self._audit = audit
        self._registry = registry
        self.status: dict = {}

    def apply(self, case_id: str, account_id: str, action: Action, approval_id) -> None:
        if not self._registry.verify(case_id, approval_id, action):
            self._audit.append("EXECUTION_BLOCKED", "account_system", "system", case_id=case_id,
                               detail={"reason": "no matching approval record",
                                       "action": action.value, "approval_id": approval_id})
            raise ReviewRequired("The account system refused: no matching approval record.")
        if action in _STATUS:
            self.status[account_id] = _STATUS[action]
        self._audit.append("ACCOUNT_STATUS_CHANGED", "account_system", "system", case_id=case_id,
                           detail={"account_id": account_id, "action": action.value,
                                   "approval_id": approval_id})


class EnforcementActionExecutor:
    def __init__(self, audit, authz, accounts, notifications):
        self._audit = audit
        self._authz = authz
        self._accounts = accounts
        self._notifications = notifications

    def run(self, actor, case: Case, evidence_ids: list) -> Action:
        """Execute the approved action. Raises ReviewRequired if anything is missing."""
        self._authz.require(actor, "execute", case.case_id)

        def block(reason: str):
            self._audit.append("EXECUTION_BLOCKED", actor.actor_id, actor.role.value,
                               case_id=case.case_id, detail={"reason": reason,
                                                             "state": case.state.value})
            raise ReviewRequired(reason)

        if case.state not in (CaseState.APPROVED, CaseState.MODIFIED):
            block("No approved decision exists for this case yet.")
        approvals = [a for a in case.approvals if not a.superseded]
        if not approvals:
            block("The approval for this case is missing or out of date.")
        approval = approvals[-1]
        ok, reason, decision_id = policy_authorization(case, approval.final_action)
        if not ok:
            block(reason)
        if decision_id != approval.policy_decision_id:
            block("The Policy Lead approval no longer matches this decision.")

        action = approval.final_action
        self._accounts.apply(case.case_id, case.reported_account, action, approval.approval_id)
        if action == Action.REFER_LE:
            self._notifications.disclose_to_law_enforcement(
                case.case_id, evidence_ids, approval.approval_id)
        self._notifications.send(case.reported_account, "enforcement_notice",
                                 plain.notice_for_reported_user(action), case.case_id)
        self._notifications.send(case.reporter_account, "report_outcome",
                                 plain.notice_for_reporter(action), case.case_id)
        return action
