"""Escalation rules (FR-07, NFR-05) and the Policy Lead authorization check.

Escalation reasons are computed from the raw evidence and the checker's flags,
NOT from what the AI says. A model that misses a threat or under-reports a
minor cannot stop a case from being treated as high-stakes.
"""
from __future__ import annotations

from typing import Optional

from . import signals
from .context import ScopedContext
from .models import (
    IRREVERSIBLE, SEVERITY, Action, Case, Draft, EscalationReason, FlagCode,
    PolicyDecisionType,
)

ADULT_AGE = 18


def detect(ctx: ScopedContext, draft: Optional[Draft], flags: list) -> list:
    reasons: list = []

    # suspected minor: report category, a known age under 18, or the reported
    # account saying they are a minor (any strength of signal escalates)
    known_ages = []
    for e in ctx.evidence:
        if e.account_id == ctx.reported_account:
            for key in ("stated_age", "doc_age", "verified_age"):
                if key in e.facts:
                    known_ages.append(e.facts[key])
    says_minor = any(
        "minor_disclosure" in signals.scan(e.content)
        for e in ctx.evidence if e.account_id == ctx.reported_account
    )
    age_flags = [f for f in flags if f.topic == "age" and f.code != FlagCode.RESOLVED_DISCREPANCY]
    if (ctx.category == "suspected_underage" or says_minor or age_flags
            or any(a < ADULT_AGE for a in known_ages)):
        reasons.append(EscalationReason(
            "suspected_minor", "This case may involve someone under 18."))

    # credible threat of violence or self-harm in the submitted messages
    if any(signals.scan(e.content) & {"threat", "self_harm"}
           for e in ctx.evidence if e.kind in ("message", "screenshot")):
        reasons.append(EscalationReason(
            "credible_threat", "A message may contain a threat of violence or self-harm."))

    if draft is not None and draft.recommended_action == Action.REFER_LE:
        reasons.append(EscalationReason(
            "law_enforcement", "The AI suggests sharing information with law enforcement."))

    unresolved = [f for f in flags if f.severity == "high"
                  and f.code in (FlagCode.CONTRADICTION, FlagCode.MISSING_EVIDENCE)]
    if draft is not None and draft.recommended_action in IRREVERSIBLE and unresolved:
        reasons.append(EscalationReason(
            "irreversible_unresolved",
            "An action that cannot be undone is suggested, and the evidence has unresolved problems."))

    if any(f.code == FlagCode.CROSS_CASE_LEAK for f in flags):
        reasons.append(EscalationReason(
            "cross_case", "Details from another case appeared in the AI draft."))
    return reasons


def policy_authorization(case: Case, final_action: Action):
    """Decide whether ``final_action`` may be approved for this case.

    Returns (ok, reason, policy_decision_id).

    Rules:
      * a high-stakes case must have been escalated before ANY approval
      * any enforcement action on a high-stakes or escalated case, and every
        law-enforcement referral, needs a current Policy Lead approval
      * the final action may be equal to or milder than what the lead authorized;
        a referral needs a lead who authorized a referral
    """
    if final_action == Action.NO_ACTION:
        if case.high_stakes and not case.escalated_once:
            return False, "This is a high-stakes case. Escalate it to the Policy Lead first.", None
        return True, "", None

    needs_lead = case.high_stakes or case.manually_escalated or final_action == Action.REFER_LE
    if not needs_lead:
        return True, "", None

    for d in reversed(case.policy_decisions):
        if d.superseded:
            continue
        if d.decision in (PolicyDecisionType.APPROVE, PolicyDecisionType.MODIFY) and d.final_action:
            milder = SEVERITY[final_action] <= SEVERITY[d.final_action]
            referral_ok = final_action != Action.REFER_LE or d.final_action == Action.REFER_LE
            if milder and referral_ok:
                return True, "", d.decision_id
            return (False,
                    "That action is stronger than what the Policy Lead approved.",
                    None)
        break  # latest current decision was not an approval
    if not case.escalated_once:
        return False, "This action needs the Policy Lead. Escalate the case first.", None
    return False, "The Policy Lead has not approved an enforcement action for this case.", None
