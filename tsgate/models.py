"""Core data types shared by every layer of the review gate."""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Role(str, enum.Enum):
    INTAKE_AGENT = "intake_agent"
    ANALYST = "analyst"
    POLICY_LEAD = "policy_lead"
    ADMIN = "admin"


class Action(str, enum.Enum):
    NO_ACTION = "no_action"
    WARN = "warn"
    SUSPEND_7D = "suspend_7d"
    BAN = "ban"
    REFER_LE = "refer_law_enforcement"


SEVERITY = {
    Action.NO_ACTION: 0,
    Action.WARN: 1,
    Action.SUSPEND_7D: 2,
    Action.BAN: 3,
    Action.REFER_LE: 4,
}

IRREVERSIBLE = {Action.BAN, Action.REFER_LE}


class Disposition(str, enum.Enum):
    APPROVE = "approve"
    MODIFY = "modify"
    REJECT = "reject"
    ESCALATE = "escalate"


class PolicyDecisionType(str, enum.Enum):
    APPROVE = "approve"
    MODIFY = "modify"
    REJECT = "reject"
    REQUEST_INFO = "request_info"


class CaseState(str, enum.Enum):
    SUBMITTED = "submitted"
    CONTEXT_ASSEMBLED = "context_assembled"
    AI_DRAFTED = "ai_drafted"
    CHECKED = "checked"
    PENDING_REVIEW = "pending_review"
    ESCALATED = "escalated"
    POLICY_DECISION = "policy_decision"
    APPROVED = "approved"
    MODIFIED = "modified"
    REJECTED = "rejected"
    EXECUTED = "executed"
    CLOSED = "closed"


class FlagCode(str, enum.Enum):
    UNCITED_CLAIM = "uncited_claim"
    UNRESOLVABLE_CITATION = "unresolvable_citation"
    UNSUPPORTED_QUOTE = "unsupported_quote"
    CROSS_CASE_LEAK = "cross_case_leak"
    CONTRADICTION = "contradiction"
    MISSING_EVIDENCE = "missing_evidence"
    LOW_CONFIDENCE = "low_confidence"
    IRREVERSIBLE_ON_WEAK_EVIDENCE = "irreversible_on_weak_evidence"
    PROVIDER_FAILURE = "provider_failure"
    RESOLVED_DISCREPANCY = "resolved_discrepancy"


EVIDENCE_KINDS = frozenset(
    {
        "message",
        "screenshot",
        "profile",
        "id_document",
        "age_estimate",
        "location",
        "secondary_verification",
        "note",
    }
)

CASE_CATEGORIES = frozenset(
    {"harassment", "threat", "scam", "fake_profile", "suspected_underage", "other"}
)


@dataclass(frozen=True)
class Evidence:
    evidence_id: str
    case_id: str
    account_id: str
    kind: str
    content: str
    facts: dict = field(default_factory=dict, compare=False, hash=False)
    created_at: str = ""


@dataclass(frozen=True)
class Claim:
    """One statement in an AI-drafted summary, with the evidence that supports it."""

    text: str
    citations: tuple = ()
    quote: Optional[str] = None


@dataclass
class Draft:
    case_id: str
    request_id: str
    claims: list
    recommended_action: Optional[Action]
    confidence: float
    rationale: str
    provider_name: str
    status: str = "ok"  # "ok" or "unavailable"
    error: str = ""
    created_at: str = ""

    def text(self) -> str:
        """All free text the AI produced, used for leak scanning."""
        parts = [c.text for c in self.claims]
        parts += [c.quote for c in self.claims if c.quote]
        parts.append(self.rationale or "")
        return "\n".join(parts)


@dataclass(frozen=True)
class Flag:
    code: FlagCode
    severity: str  # "info", "warning", "high"
    message: str  # plain language, written for a non-technical analyst
    evidence_ids: tuple = ()
    topic: str = ""  # e.g. "age", used by the escalation detector


@dataclass(frozen=True)
class EscalationReason:
    code: str
    message: str


@dataclass
class ApprovalRecord:
    approval_id: str
    case_id: str
    approver_id: str
    approver_role: str
    disposition: Disposition
    final_action: Action
    ai_original_action: Optional[Action]
    note: str
    ts: str
    policy_decision_id: Optional[str] = None
    review_seconds: float = 0.0
    superseded: bool = False


@dataclass
class PolicyDecision:
    decision_id: str
    case_id: str
    lead_id: str
    decision: PolicyDecisionType
    final_action: Optional[Action]
    note: str
    ts: str
    superseded: bool = False


@dataclass
class Case:
    case_id: str
    reporter_account: str
    reported_account: str
    category: str
    state: CaseState = CaseState.SUBMITTED
    draft: Optional[Draft] = None
    draft_history: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    escalation_reasons: list = field(default_factory=list)
    manually_escalated: bool = False
    escalated_once: bool = False
    policy_decisions: list = field(default_factory=list)
    approvals: list = field(default_factory=list)
    executed_action: Optional[Action] = None
    pending_since: float = 0.0
    opened_at: str = ""

    @property
    def high_stakes(self) -> bool:
        return bool(self.escalation_reasons)
