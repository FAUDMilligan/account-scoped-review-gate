"""Scripted walkthrough of the review gate: normal paths and exception paths.

    python demo.py

Uses only the synthetic cases in data/synthetic_cases.json and the offline
rule-based provider. Each step states what is expected and asserts it, so the
script fails loudly if behavior ever drifts.
"""
from __future__ import annotations

import sys
from pathlib import Path

from tsgate import DEMO_ACTORS as A
from tsgate import Action, Disposition, PolicyDecisionType, ReviewGate
from tsgate.errors import (
    AcknowledgementRequired, CrossCaseAccessError, EscalationRequired, GateError,
    ImmutableLogError, PermissionDenied, ReviewRequired, TaggingError,
)
from tsgate.models import Claim
from tsgate.provider import RawDraft

DATA = str(Path(__file__).parent / "data" / "synthetic_cases.json")
ana, ben, lee, ivy, ada = (A[k] for k in
                           ("analyst_ana", "analyst_ben", "lead_lee", "intake_ivy", "admin_ada"))


def title(text: str) -> None:
    print("\n" + "=" * 78 + f"\n{text}\n" + "=" * 78)


def expect_blocked(label: str, exc_type, fn) -> None:
    try:
        fn()
    except exc_type as exc:
        print(f"  BLOCKED  {label}\n           -> {type(exc).__name__}: {exc}")
        return
    print(f"  !! NOT BLOCKED: {label}")
    sys.exit(1)


def show_flags(case) -> None:
    for f in case.flags:
        print(f"  flag [{f.severity:7}] {f.code.value}: {f.message}")
    if not case.flags:
        print("  flags: none (a person still has to approve)")
    if case.escalation_reasons:
        print("  high-stakes:", ", ".join(r.code for r in case.escalation_reasons))


def main() -> None:
    gate = ReviewGate()
    gate.load_synthetic(DATA)
    eng = gate.engine

    title("1. Normal path: harassment report, no flags (CASE-1001)")
    case = eng.request_triage(ana, "CASE-1001")
    d = case.draft
    print(f"  AI suggests: {d.recommended_action.value} (confidence {d.confidence})")
    for c in d.claims:
        print(f"  claim: {c.text}  cites {list(c.citations)}")
    show_flags(case)
    expect_blocked("execute before any human approval", ReviewRequired,
                   lambda: eng.execute(ana, "CASE-1001"))
    rec = eng.decide(ana, "CASE-1001", Disposition.APPROVE)
    print(f"  analyst approved -> {rec.approval_id}, final action {rec.final_action.value}")
    eng.execute(ana, "CASE-1001")
    print("  executed. Reported account status:", gate.accounts.status["acct_1001b"])
    assert gate.accounts.status["acct_1001b"] == "warned"

    title("2. Case isolation: a faulty 'similar reports' lookup is stopped (CASE-1002)")
    ctx = gate.context.build(ana, "CASE-1002", "demo")
    print("  AI context for CASE-1002 holds only:", ctx.evidence_ids())
    leaky = ReviewGate(retriever=lambda cid: gate.store.evidence_for_case("CASE-1001"))
    leaky.load_synthetic(DATA)
    expect_blocked("context that includes CASE-1001 evidence while triaging CASE-1002",
                   CrossCaseAccessError, lambda: leaky.engine.request_triage(ana, "CASE-1002"))

    title("3. Untagged and mis-tagged evidence is refused (FR-02)")
    expect_blocked("evidence with no case ID", TaggingError,
                   lambda: gate.add_evidence(ivy, "", "acct_1002a", "message", "hello"))
    expect_blocked("evidence tagged to an account that is not in the case", TaggingError,
                   lambda: gate.add_evidence(ivy, "CASE-1002", "acct_1001a", "message", "hello"))

    title("4. Suspected minor with contradicting age evidence (CASE-1003)")
    case = eng.request_triage(ana, "CASE-1003")
    show_flags(case)
    expect_blocked("analyst approves directly (must escalate first)", (EscalationRequired, AcknowledgementRequired),
                   lambda: eng.decide(ana, "CASE-1003", Disposition.APPROVE, acknowledge_flags=True))
    eng.escalate(ana, "CASE-1003", "Age evidence disagrees; I cannot settle it.")
    expect_blocked("analyst role tries to record a Policy Lead decision", PermissionDenied,
                   lambda: eng.policy_decide(ana, "CASE-1003", PolicyDecisionType.REQUEST_INFO, note="x"))
    eng.policy_decide(lee, "CASE-1003", PolicyDecisionType.REQUEST_INFO,
                      note="Ask the user for a live ID check before any decision.")
    print("  Policy Lead asked for a secondary verification.")
    for item in gate.held_back_evidence(DATA, "CASE-1003"):
        ev = gate.add_evidence(ivy, "CASE-1003", "acct_1003b", item["kind"], item["content"], item["facts"])
        print(f"  intake added {ev.evidence_id} ({ev.kind})")
    case = eng.request_triage(ana, "CASE-1003")
    show_flags(case)
    rec = eng.decide(ana, "CASE-1003", Disposition.APPROVE, note="Age confirmed by live check.",
                     acknowledge_flags=True)
    print(f"  analyst approved {rec.final_action.value} -> {rec.approval_id}")
    eng.execute(ana, "CASE-1003")

    title("5. Credible threat: AI suggests a ban, Policy Lead must approve (CASE-1004)")
    case = eng.request_triage(ana, "CASE-1004")
    print(f"  AI suggests: {case.draft.recommended_action.value}")
    show_flags(case)
    expect_blocked("analyst approves the ban before escalating", EscalationRequired,
                   lambda: eng.decide(ana, "CASE-1004", Disposition.APPROVE))
    eng.escalate(ana, "CASE-1004", "Direct threat to the reporter.")
    pd = eng.policy_decide(lee, "CASE-1004", PolicyDecisionType.MODIFY, Action.SUSPEND_7D,
                           "Suspend now, review the history before a permanent ban.")
    expect_blocked("analyst asks for a stronger action than the Policy Lead approved",
                   EscalationRequired,
                   lambda: eng.decide(ana, "CASE-1004", Disposition.MODIFY, Action.BAN, "Stronger"))
    rec = eng.decide(ana, "CASE-1004", Disposition.MODIFY, Action.SUSPEND_7D, "Following lead decision.")
    print(f"  stored decision: AI said {rec.ai_original_action.value}, executed record says {rec.final_action.value}")
    assert rec.ai_original_action == Action.BAN and rec.final_action == Action.SUSPEND_7D
    eng.execute(ben, "CASE-1004")
    print("  executed. Reported account status:", gate.accounts.status["acct_1004b"])

    title("6. Contradicting evidence is flagged, not resolved (CASE-1006)")
    case = eng.request_triage(ana, "CASE-1006")
    show_flags(case)
    expect_blocked("approve a flagged draft without reading the flags", AcknowledgementRequired,
                   lambda: eng.decide(ana, "CASE-1006", Disposition.APPROVE))

    title("7. A model that fabricates or fails is caught (checker + exception path)")

    class Fabricator:
        name = "faulty-fabricator"

        def draft(self, ctx):
            return RawDraft([Claim("The reported user is a minor.", ()),
                             Claim("They wrote an abusive message.", (ctx.evidence_ids()[0],),
                                   "words that were never written")],
                            Action.BAN, 0.97, "confident but unsupported")

    class Broken:
        name = "faulty-crash"

        def draft(self, ctx):
            raise RuntimeError("model server unreachable")

    for provider in (Fabricator(), Broken()):
        g2 = ReviewGate(provider=provider)
        g2.load_synthetic(DATA)
        c2 = g2.engine.request_triage(ana, "CASE-1005")
        print(f"  provider {provider.name}: case is {c2.state.value}")
        show_flags(c2)
        assert c2.state.value == "pending_review"

    title("8. Role limits and the audit log (FR-10, NFR-08)")
    expect_blocked("intake agent tries to read a case", PermissionDenied,
                   lambda: eng.get_case(ivy, "CASE-1001"))
    expect_blocked("admin tries to execute an action", PermissionDenied,
                   lambda: eng.execute(ada, "CASE-1005"))
    expect_blocked("admin tries to edit an audit entry", ImmutableLogError,
                   lambda: gate.audit_edit_attempt(ada, 1, "edit"))
    ok, bad = gate.audit.verify_chain()
    print(f"  audit entries: {gate.audit.count()}; chain intact: {ok}")
    assert ok

    print("\nDemo finished: every expected path behaved as designed.")


if __name__ == "__main__":
    try:
        main()
    except GateError as exc:
        print("Unexpected error:", type(exc).__name__, exc)
        sys.exit(1)
