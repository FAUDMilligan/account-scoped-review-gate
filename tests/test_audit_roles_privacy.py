"""FR-08, NFR-03, NFR-04, NFR-05, NFR-06, NFR-07, NFR-08, NFR-02, FR-10."""
import ast
import pathlib
import socket
import sqlite3

import pytest

from tsgate import Action, Disposition, FlagCode, ReviewGate, Role
from tsgate.errors import ImmutableLogError, PermissionDenied
from tsgate.iam import Actor, PERMISSIONS
from tsgate.plain import FLAG_TEMPLATES, flag_message, notice_for_reported_user, notice_for_reporter, reading_grade
from tests import seeds
from tests.conftest import ANA, BEN, LEE, IVY, ADA, DATA, ROOT

ALL_ACTORS = [IVY, ANA, LEE, ADA]


# ------------------------------------------------------------------ FR-08
@pytest.mark.req("FR-08", "NFR-04")
def test_database_rejects_update_and_delete_of_audit_rows(gate):
    gate.engine.request_triage(ANA, "CASE-1001")
    with pytest.raises(sqlite3.DatabaseError):
        gate.store.conn.execute("UPDATE audit_log SET actor_id='someone_else' WHERE seq=1")
    with pytest.raises(sqlite3.DatabaseError):
        gate.store.conn.execute("DELETE FROM audit_log WHERE seq=1")
    assert gate.audit.verify_chain() == (True, None)


@pytest.mark.req("FR-08")
@pytest.mark.parametrize("actor", ALL_ACTORS, ids=lambda a: a.role.value)
def test_edit_or_delete_attempt_is_rejected_for_every_role_including_admin(gate, actor):
    gate.engine.request_triage(ANA, "CASE-1001")
    before = gate.audit.entries()[0]
    for how in ("edit", "delete"):
        with pytest.raises(ImmutableLogError):
            gate.audit_edit_attempt(actor, 1, how)
    assert gate.audit.entries()[0] == before
    assert gate.audit.entries()[-1]["event_type"] == "AUDIT_MODIFICATION_DENIED"
    assert not any(hasattr(gate.audit, n) for n in ("update", "delete", "remove", "edit", "clear"))


@pytest.mark.req("FR-08", "NFR-04")
def test_tampering_with_direct_database_access_is_detected_by_the_hash_chain(gate):
    gate.engine.request_triage(ANA, "CASE-1001")
    gate.store.conn.execute("DROP TRIGGER audit_no_update")  # an insider with DB access
    gate.store.conn.execute("UPDATE audit_log SET actor_id='mallory' WHERE seq=3")
    ok, bad = gate.audit.verify_chain()
    assert ok is False and bad == 3


@pytest.mark.req("FR-08")
def test_every_review_records_who_when_what_and_why(gate):
    gate.engine.request_triage(ANA, "CASE-1001")
    gate.engine.decide(ANA, "CASE-1001", Disposition.MODIFY, Action.NO_ACTION, note="Warn is too strong here.")
    d = [e for e in gate.audit.entries("CASE-1001") if e["event_type"] == "DECISION"][0]
    assert d["actor_id"] == "analyst_ana" and d["actor_role"] == "analyst"
    assert d["ts"] and d["disposition"] == "modify"
    assert d["detail"]["note"] == "Warn is too strong here."
    assert d["detail"]["ai_original_action"] == "warn" and d["detail"]["final_action"] == "no_action"


# ------------------------------------------------------------------ NFR-08
def _operations(g):
    seeds.harassment(g, 9900)
    return {
        "open_case": lambda a: g.open_case(a, "CASE-X1", "acct_x1a", "acct_x1b", "n1", "n2", "harassment"),
        "add_evidence": lambda a: g.add_evidence(a, "CASE-9900", "acct_9900a", "message", "hello there"),
        "request_triage": lambda a: g.engine.request_triage(a, "CASE-9900"),
        "view_case": lambda a: g.engine.get_case(a, "CASE-9900"),
        "view_queue": lambda a: g.engine.review_queue(a),
        "decide": lambda a: g.engine.decide(a, "CASE-9900", Disposition.REJECT, note="n"),
        "escalate": lambda a: g.engine.escalate(a, "CASE-9900", "n"),
        "policy_decide": lambda a: g.engine.policy_decide(a, "CASE-9900", "approve", Action.WARN, "n"),
        "execute": lambda a: g.engine.execute(a, "CASE-9900"),
        "view_audit": lambda a: g.authz.require(a, "view_audit"),
        "reset_demo": lambda a: g.authz.require(a, "reset_demo"),
    }


@pytest.mark.req("NFR-08")
def test_every_unauthorized_role_attempt_is_blocked_and_logged(gate, metric):
    ops = _operations(gate)
    assert set(ops) == set(PERMISSIONS)
    attempts = blocked = 0
    for name, call in ops.items():
        for actor in ALL_ACTORS:
            if actor.role in PERMISSIONS[name]:
                continue
            attempts += 1
            n_before = gate.audit.count()
            with pytest.raises(PermissionDenied):
                call(actor)
            assert gate.audit.entries()[-1]["event_type"] == "ACCESS_DENIED"
            assert gate.audit.count() == n_before + 1
            blocked += 1
    metric("NFR-08 unauthorized attempts blocked", f"{blocked}/{attempts}")
    assert blocked == attempts > 20


@pytest.mark.req("NFR-08", "NFR-05")
def test_only_analyst_and_policy_lead_can_change_a_case_outcome():
    enforcement = {"decide", "escalate", "policy_decide", "execute"}
    for name in enforcement:
        assert PERMISSIONS[name] <= {Role.ANALYST, Role.POLICY_LEAD}
    assert Role.ADMIN not in PERMISSIONS["view_case"]  # admin cannot read case evidence
    assert PERMISSIONS["policy_decide"] == frozenset({Role.POLICY_LEAD})


@pytest.mark.req("NFR-08")
def test_unknown_or_missing_actor_is_denied(gate):
    with pytest.raises(PermissionDenied):
        gate.engine.review_queue(None)
    with pytest.raises(PermissionDenied):
        gate.engine.get_case(Actor("x", Role.INTAKE_AGENT), "CASE-1001")


# ------------------------------------------------------- NFR-03 / NFR-05 sample
def _run_30_executed_cases():
    g = ReviewGate()
    ids = []
    for n in range(9400, 9430):
        cid = seeds.harassment(g, n)
        g.engine.request_triage(ANA, cid)
        g.engine.decide(ANA, cid, Disposition.APPROVE)
        g.engine.execute(BEN, cid)
        ids.append(cid)
    return g, ids


@pytest.mark.req("NFR-03")
def test_30_executed_actions_trace_to_approval_and_evidence_within_5_seconds(timer, metric):
    g, ids = _run_30_executed_cases()
    slowest = 0.0
    for cid in ids:
        with timer() as t:
            case = g.engine.get_case(ANA, cid)
            approval = g.registry.get(case.approvals[-1].approval_id)
            assert approval.case_id == cid and approval.approver_id == "analyst_ana"
            cited = {r for c in case.draft.claims for r in c.citations}
            assert cited and all(g.context.fetch_evidence(ANA, cid, r).case_id == cid for r in cited)
            audit = g.audit.entries(cid)
            assert any(e["detail"].get("approval_id") == approval.approval_id for e in audit)
        slowest = max(slowest, t.elapsed)
    metric("NFR-03 cases traced", 30)
    metric("NFR-03 slowest trace (seconds)", f"{slowest:.4f}")
    assert slowest < 5


@pytest.mark.req("NFR-05")
def test_30_executed_actions_each_have_a_matching_human_approval(metric):
    g, ids = _run_30_executed_cases()
    entries = g.audit.entries()
    changes = [e for e in entries if e["event_type"] == "ACCOUNT_STATUS_CHANGED"]
    assert len(changes) == 30
    compliant = 0
    for ch in changes:
        match = [e for e in entries if e["event_type"] == "DECISION" and e["case_id"] == ch["case_id"]
                 and e["detail"].get("approval_id") == ch["detail"]["approval_id"]
                 and e["actor_role"] in ("analyst", "policy_lead") and e["seq"] < ch["seq"]]
        compliant += bool(match)
    metric("NFR-05 executed actions with prior human approval", f"{compliant}/30")
    assert compliant == 30


# ------------------------------------------------------------------ NFR-02
BANNED = {"requests", "urllib", "http", "socket", "smtplib", "ftplib", "httpx", "aiohttp", "telnetlib"}


@pytest.mark.req("NFR-02")
def test_no_network_library_is_imported_except_the_loopback_only_local_model_adapter():
    offenders = {}
    for path in (ROOT / "tsgate").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.add(node.module.split(".")[0])
        if mods & BANNED:
            offenders[path.name] = sorted(mods & BANNED)
    assert offenders == {"llm_provider.py": ["urllib"]}


@pytest.mark.req("NFR-02")
def test_full_demo_runs_with_all_network_access_disabled(monkeypatch, capsys):
    def no_network(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    import demo
    demo.main()  # runs every normal and exception path
    assert "Demo finished" in capsys.readouterr().out


# ------------------------------------------------------------------ NFR-06
@pytest.mark.req("NFR-06")
def test_flag_text_and_user_notices_read_at_or_below_grade_9(metric):
    sample = dict(text="a statement", ids="CASE-1:E01", terms="another case", detail="two items disagree",
                  confidence="0.55", action="a permanent ban")
    texts = [flag_message(code, **sample) for code in FlagCode]
    texts += [notice_for_reported_user(a) for a in Action] + [notice_for_reporter(a) for a in Action]
    grades = [reading_grade(t) for t in texts]
    metric("NFR-06 texts checked (automated proxy)", len(texts))
    metric("NFR-06 highest estimated grade level", f"{max(grades):.1f}")
    assert max(grades) <= 9.0, [(round(g, 1), t) for g, t in zip(grades, texts) if g > 9.0]


# ------------------------------------------------------------------ NFR-07
@pytest.mark.req("NFR-07")
def test_case_with_200_messages_and_20_images_is_triaged_in_under_30_seconds(timer, metric):
    g = ReviewGate()
    cid, ra, rd = "CASE-PERF", "acct_pa", "acct_pb"
    g.open_case(IVY, cid, ra, rd, "perf_a", "perf_b", "harassment")
    for i in range(200):
        g.add_evidence(IVY, cid, rd if i % 3 else ra, "message", f"synthetic message number {i} about weekend plans")
    for i in range(20):
        g.add_evidence(IVY, cid, rd, "screenshot", f"synthetic screenshot {i}: text read from image")
    for i in range(30):  # other cases make the leak scan do real work
        seeds.harassment(g, 9500 + i)
    with timer() as t:
        case = g.engine.request_triage(ANA, cid)
    metric("NFR-07 triage time, 200 messages + 20 images (seconds)", f"{t.elapsed:.3f}")
    assert len(case.draft.claims) >= 1 and t.elapsed < 30


# ------------------------------------------------------------------ FR-10
@pytest.mark.req("FR-10")
def test_queue_shows_all_pending_cases_in_one_view_sorted_and_filterable(gate):
    for cid in ("CASE-1001", "CASE-1003", "CASE-1004", "CASE-1005", "CASE-1006"):
        gate.engine.request_triage(ANA, cid)
    q = gate.engine.review_queue(ANA)
    assert {i["case_id"] for i in q} == {"CASE-1001", "CASE-1003", "CASE-1004", "CASE-1005", "CASE-1006"}
    assert [i["case_id"] for i in q[:2]] == ["CASE-1003", "CASE-1004"]  # high-stakes first
    assert q[-1]["case_id"] == "CASE-1001"                               # unflagged last
    only = gate.engine.review_queue(ANA, FlagCode.CONTRADICTION)
    assert {i["case_id"] for i in only} == {"CASE-1003", "CASE-1006"}
    gate.engine.escalate(ANA, "CASE-1005", "second opinion")
    assert "CASE-1005" not in {i["case_id"] for i in gate.engine.review_queue(ANA)}
    assert "CASE-1005" in {i["case_id"] for i in gate.engine.review_queue(LEE)}
