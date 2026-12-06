"""FR-05, FR-06, FR-07, FR-09, NFR-05: the human-review gate and execution controls."""
import pytest

from tsgate import Action, CaseState, Disposition, PolicyDecisionType, ReviewGate
from tsgate.errors import (
    AcknowledgementRequired, EscalationRequired, GateError, InvalidTransition,
    PermissionDenied, ReviewRequired,
)
from tsgate.models import ApprovalRecord, Claim, utcnow_iso
from tsgate.provider import RawDraft
from tests import seeds
from tests.conftest import ANA, BEN, LEE, IVY, ADA, DATA
from tests.fakes import ScriptedProvider, ThreatBlindProvider, CrashingProvider


def blocked_events(g):
    return [e for e in g.audit.entries() if e["event_type"] == "EXECUTION_BLOCKED"]


# ------------------------------------------------------------------ FR-05
@pytest.mark.req("FR-05", "FR-09")
@pytest.mark.parametrize("cid", ["CASE-1001", "CASE-1005", "CASE-1006"])  # unflagged AND flagged drafts
def test_no_draft_executes_without_a_human_decision(gate, cid):
    gate.engine.request_triage(ANA, cid)
    acct = gate.store.get_case_row(cid)["reported_account"]
    assert gate.engine.get_case(ANA, cid).state == CaseState.PENDING_REVIEW
    with pytest.raises(ReviewRequired):
        gate.engine.execute(ANA, cid)
    assert acct not in gate.accounts.status
    assert blocked_events(gate), "the blocked attempt must be logged"


@pytest.mark.req("FR-05")
def test_unflagged_draft_still_waits_for_explicit_approval(gate):
    case = gate.engine.request_triage(ANA, "CASE-1001")
    assert case.flags == [] and case.state == CaseState.PENDING_REVIEW
    assert case.approvals == []


@pytest.mark.req("FR-05")
def test_flagged_draft_cannot_be_approved_without_acknowledging_flags(gate):
    gate.engine.request_triage(ANA, "CASE-1006")
    with pytest.raises(AcknowledgementRequired):
        gate.engine.decide(ANA, "CASE-1006", Disposition.APPROVE)
    assert gate.engine.get_case(ANA, "CASE-1006").approvals == []
    rec = gate.engine.decide(ANA, "CASE-1006", Disposition.APPROVE, acknowledge_flags=True)
    assert rec.final_action == Action.NO_ACTION


@pytest.mark.req("FR-05", "FR-09")
def test_forged_approval_cannot_move_an_account(gate):
    """Even if code mutates a case and fakes a record, the account system re-checks the registry."""
    gate.engine.request_triage(ANA, "CASE-1005")
    case = gate.engine._cases["CASE-1005"]
    forged = ApprovalRecord("APR-FORGED", "CASE-1005", "analyst_ana", "analyst", Disposition.APPROVE,
                            Action.BAN, Action.BAN, "", utcnow_iso())
    case.state = CaseState.APPROVED
    case.approvals.append(forged)
    with pytest.raises(ReviewRequired):
        gate.engine.execute(ANA, "CASE-1005")
    with pytest.raises(ReviewRequired):  # calling the sink directly
        gate.accounts.apply("CASE-1005", "acct_1005b", Action.BAN, "APR-FORGED")
    assert "acct_1005b" not in gate.accounts.status


@pytest.mark.req("FR-09")
def test_disclosure_to_law_enforcement_needs_a_matching_referral_approval(gate):
    with pytest.raises(ReviewRequired):
        gate.notifications.disclose_to_law_enforcement("CASE-1004", ["CASE-1004:E01"], "APR-NOPE")
    assert not [n for n in gate.notifications.outbox if n.to == "law_enforcement"]


@pytest.mark.req("FR-09")
@pytest.mark.parametrize("state_steps", ["submitted", "escalated", "rejected"])
def test_execute_is_blocked_in_every_non_approved_state(gate, state_steps):
    cid = "CASE-1001"
    if state_steps != "submitted":
        gate.engine.request_triage(ANA, cid)
    if state_steps == "escalated":
        gate.engine.escalate(ANA, cid, "please look")
    if state_steps == "rejected":
        gate.engine.decide(ANA, cid, Disposition.REJECT, note="not convinced")
    with pytest.raises(ReviewRequired):
        gate.engine.execute(ANA, cid)
    assert "acct_1001b" not in gate.accounts.status


@pytest.mark.req("FR-09")
def test_approval_does_not_survive_new_evidence(gate):
    gate.engine.request_triage(ANA, "CASE-1001")
    rec = gate.engine.decide(ANA, "CASE-1001", Disposition.APPROVE)
    gate.add_evidence(IVY, "CASE-1001", "acct_1001a", "message", "Another message arrived after approval.")
    case = gate.engine.request_triage(ANA, "CASE-1001")   # allowed while approved but not executed
    assert case.state == CaseState.PENDING_REVIEW
    assert gate.registry.get(rec.approval_id).superseded
    with pytest.raises(ReviewRequired):
        gate.engine.execute(ANA, "CASE-1001")
    assert not gate.registry.verify("CASE-1001", rec.approval_id, Action.WARN)


# ------------------------------------------------------------------ FR-06
def _ban_gate():
    """A provider that recommends a permanent ban, with a real citation, on a plain case."""
    def factory(ctx):
        return RawDraft([Claim("A message was hostile.", (ctx.evidence_ids()[0],))],
                        Action.BAN, 0.9, "hostile")
    g = ReviewGate(provider=ScriptedProvider(factory=factory))
    seeds.benign(g, 9100)
    return g, "CASE-9100", "acct_9100b"


@pytest.mark.req("FR-06")
def test_modified_decision_is_what_executes_and_ai_original_is_kept(metric):
    g, cid, acct = _ban_gate()
    case = g.engine.request_triage(ANA, cid)
    assert case.draft.recommended_action == Action.BAN
    rec = g.engine.decide(ANA, cid, Disposition.MODIFY, Action.SUSPEND_7D, note="First report; suspend only.")
    assert rec.final_action == Action.SUSPEND_7D
    assert rec.ai_original_action == Action.BAN
    g.engine.execute(ANA, cid)
    assert g.accounts.status[acct] == "suspended_7d"
    assert g.engine.get_case(ANA, cid).draft.recommended_action == Action.BAN  # AI version kept separately
    logged = [e for e in g.audit.entries(cid) if e["event_type"] == "DECISION"][0]
    assert logged["detail"]["final_action"] == "suspend_7d" and logged["detail"]["ai_original_action"] == "ban"


@pytest.mark.req("FR-06")
def test_reject_leaves_account_untouched_and_allows_retriage_or_close():
    g, cid, acct = _ban_gate()
    g.engine.request_triage(ANA, cid)
    g.engine.decide(ANA, cid, Disposition.REJECT, note="Not enough.")
    assert g.engine.get_case(ANA, cid).state == CaseState.REJECTED and acct not in g.accounts.status
    g.engine.close_without_action(ANA, cid)
    assert g.engine.get_case(ANA, cid).state == CaseState.CLOSED


@pytest.mark.req("FR-06")
def test_modify_and_reject_require_a_note_and_modify_requires_an_action(gate):
    gate.engine.request_triage(ANA, "CASE-1001")
    with pytest.raises(GateError):
        gate.engine.decide(ANA, "CASE-1001", Disposition.REJECT)
    with pytest.raises(GateError):
        gate.engine.decide(ANA, "CASE-1001", Disposition.MODIFY, note="why")
    with pytest.raises(GateError):
        gate.engine.decide(ANA, "CASE-1001", Disposition.MODIFY, Action.WARN)


@pytest.mark.req("FR-05", "FR-06")
def test_when_the_ai_fails_the_analyst_must_choose_the_action_themselves():
    g = ReviewGate(provider=CrashingProvider())
    seeds.harassment(g, 9200)
    case = g.engine.request_triage(ANA, "CASE-9200")
    assert case.state == CaseState.PENDING_REVIEW and case.draft.status == "unavailable"
    assert [f.code.value for f in case.flags] == ["provider_failure"]
    with pytest.raises(GateError):
        g.engine.decide(ANA, "CASE-9200", Disposition.APPROVE, acknowledge_flags=True)
    rec = g.engine.decide(ANA, "CASE-9200", Disposition.MODIFY, Action.WARN,
                          "Reviewed by hand.", acknowledge_flags=True)
    assert rec.ai_original_action is None and rec.final_action == Action.WARN


# ------------------------------------------------------------------ FR-07
@pytest.mark.req("FR-07")
def test_analyst_escalation_notifies_policy_lead_and_blocks_progress_until_decision(gate):
    gate.engine.request_triage(ANA, "CASE-1005")
    gate.engine.escalate(ANA, "CASE-1005", "Looks organized; need a second opinion.")
    note = [n for n in gate.notifications.outbox if n.kind == "escalation"][0]
    assert note.to == "policy_lead" and note.case_id == "CASE-1005"
    with pytest.raises(InvalidTransition):  # analyst cannot act while it waits
        gate.engine.decide(ANA, "CASE-1005", Disposition.APPROVE, acknowledge_flags=True)
    with pytest.raises(PermissionDenied):   # only the Policy Lead can decide
        gate.engine.policy_decide(ANA, "CASE-1005", PolicyDecisionType.APPROVE, note="x")
    pd = gate.engine.policy_decide(LEE, "CASE-1005", PolicyDecisionType.APPROVE, note="Agree.")
    assert pd.final_action == Action.SUSPEND_7D
    assert gate.engine.get_case(LEE, "CASE-1005").state == CaseState.PENDING_REVIEW


@pytest.mark.req("FR-07", "NFR-05")
@pytest.mark.parametrize("cid,reason", [("CASE-1003", "suspected_minor"), ("CASE-1004", "credible_threat")])
def test_high_stakes_cases_cannot_be_approved_before_escalation(gate, cid, reason):
    case = gate.engine.request_triage(ANA, cid)
    assert reason in {r.code for r in case.escalation_reasons}
    for disposition, action in ((Disposition.APPROVE, None), (Disposition.MODIFY, Action.NO_ACTION)):
        with pytest.raises(EscalationRequired):
            gate.engine.decide(ANA, cid, disposition, action, "x", acknowledge_flags=True)
    assert gate.engine.get_case(ANA, cid).approvals == []


@pytest.mark.req("FR-07")
def test_threat_is_escalated_even_when_the_model_misses_it():
    g = ReviewGate(provider=ThreatBlindProvider())
    g.load_synthetic(DATA)
    case = g.engine.request_triage(ANA, "CASE-1004")
    assert case.draft.recommended_action == Action.NO_ACTION       # the model missed it
    assert "credible_threat" in {r.code for r in case.escalation_reasons}  # the gate did not


@pytest.mark.req("FR-07", "NFR-05")
def test_law_enforcement_referral_needs_a_policy_lead_who_approved_a_referral():
    def factory(ctx):
        return RawDraft([Claim("A message was hostile.", (ctx.evidence_ids()[0],))],
                        Action.REFER_LE, 0.9, "refer")
    g = ReviewGate(provider=ScriptedProvider(factory=factory))
    seeds.benign(g, 9300)
    case = g.engine.request_triage(ANA, "CASE-9300")
    assert "law_enforcement" in {r.code for r in case.escalation_reasons}
    with pytest.raises(EscalationRequired):
        g.engine.decide(ANA, "CASE-9300", Disposition.APPROVE)
    g.engine.escalate(ANA, "CASE-9300", "Possible referral.")
    g.engine.policy_decide(LEE, "CASE-9300", PolicyDecisionType.MODIFY, Action.BAN, "Ban only, no referral.")
    with pytest.raises(EscalationRequired):  # the lead did not authorize a referral
        g.engine.decide(ANA, "CASE-9300", Disposition.APPROVE)
    assert not [n for n in g.notifications.outbox if n.to == "law_enforcement"]


@pytest.mark.req("FR-07", "NFR-05")
def test_policy_lead_approved_referral_is_the_only_way_data_leaves():
    def factory(ctx):
        return RawDraft([Claim("A message was hostile.", (ctx.evidence_ids()[0],))],
                        Action.REFER_LE, 0.9, "refer")
    g = ReviewGate(provider=ScriptedProvider(factory=factory))
    seeds.benign(g, 9301)
    g.engine.request_triage(ANA, "CASE-9301")
    g.engine.escalate(ANA, "CASE-9301", "Possible referral.")
    g.engine.policy_decide(LEE, "CASE-9301", PolicyDecisionType.APPROVE, note="Refer.")
    g.engine.decide(ANA, "CASE-9301", Disposition.APPROVE)
    g.engine.execute(BEN, "CASE-9301")
    package = [n for n in g.notifications.outbox if n.to == "law_enforcement"]
    assert len(package) == 1
    assert all(e.startswith("CASE-9301:") for e in package[0].payload["evidence_ids"])  # this case only


@pytest.mark.req("FR-07", "FR-06")
def test_section7_representative_scenario_end_to_end(gate):
    """The suspected-minor walkthrough from the Assignment 1 report, step by step."""
    case = gate.engine.request_triage(ANA, "CASE-1003")
    assert {"contradiction", "missing_evidence"} <= {f.code.value for f in case.flags}
    gate.engine.escalate(ANA, "CASE-1003", "Cannot settle the age signal.")
    gate.engine.policy_decide(LEE, "CASE-1003", PolicyDecisionType.REQUEST_INFO, note="Get a live ID check.")
    for item in gate.held_back_evidence(DATA, "CASE-1003"):
        gate.add_evidence(IVY, "CASE-1003", "acct_1003b", item["kind"], item["content"], item["facts"])
    case = gate.engine.request_triage(ANA, "CASE-1003")
    assert "resolved_discrepancy" in {f.code.value for f in case.flags}
    rec = gate.engine.decide(ANA, "CASE-1003", Disposition.APPROVE, note="Confirmed adult.", acknowledge_flags=True)
    assert rec.final_action == Action.NO_ACTION
    gate.engine.execute(ANA, "CASE-1003")
    events = [e["event_type"] for e in gate.audit.entries("CASE-1003")]
    for needed in ("ESCALATION_REQUIRED", "POLICY_DECISION", "RETRIAGE_REQUESTED", "DECISION"):
        assert needed in events
    assert gate.accounts.status.get("acct_1003b") is None  # no enforcement happened
