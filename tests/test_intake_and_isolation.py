"""FR-01, FR-02, NFR-01: tagging at intake and case-scoped AI context."""
import random
import sqlite3

import pytest

from tsgate import Action, ReviewGate
from tsgate.models import Claim
from tsgate.provider import RawDraft
from tsgate.errors import CrossCaseAccessError, TaggingError
from tests import seeds
from tests.conftest import ANA, IVY, DATA
from tests.fakes import RecordingProvider, CrossCitingProvider, ScriptedProvider


# ---------------------------------------------------------------- FR-02 tagging
@pytest.mark.req("FR-02")
@pytest.mark.parametrize("case_id,account_id,kind,content", [
    ("", "acct_1001a", "message", "hello"),            # no case ID
    (None, "acct_1001a", "message", "hello"),
    ("CASE-1001", "", "message", "hello"),             # no account ID
    ("CASE-1001", None, "message", "hello"),
    ("CASE-9999", "acct_1001a", "message", "hello"),   # unknown case
    ("CASE-1001", "acct_1002a", "message", "hello"),   # account from another case
    ("CASE-1001", "acct_1001a", "voicemail", "hello"), # unknown kind
    ("CASE-1001", "acct_1001a", "message", "   "),     # empty content
])
def test_untagged_or_mistagged_evidence_is_refused_and_logged(gate, case_id, account_id, kind, content):
    before = len(gate.store.evidence_for_case("CASE-1001"))
    with pytest.raises(TaggingError):
        gate.add_evidence(IVY, case_id, account_id, kind, content)
    assert len(gate.store.evidence_for_case("CASE-1001")) == before
    assert gate.audit.entries()[-1]["event_type"] == "EVIDENCE_REJECTED"


@pytest.mark.req("FR-02")
def test_database_itself_rejects_untagged_rows(gate):
    """Backstop: even code that skips the intake service cannot store untagged evidence."""
    with pytest.raises(sqlite3.IntegrityError):
        gate.store.conn.execute(
            "INSERT INTO evidence VALUES ('X1','', 'acct_1001a','message','hi','{}','t')")
    with pytest.raises(sqlite3.IntegrityError):
        gate.store.conn.execute(
            "INSERT INTO evidence VALUES ('X2','CASE-1001','','message','hi','{}','t')")


@pytest.mark.req("FR-02")
def test_retrieving_evidence_from_another_case_is_blocked_and_logged(gate):
    with pytest.raises(CrossCaseAccessError):
        gate.context.fetch_evidence(ANA, "CASE-1001", "CASE-1002:E01")
    with pytest.raises(CrossCaseAccessError):
        gate.context.fetch_evidence(ANA, "CASE-1001", "NOPE:E01")
    assert gate.audit.entries()[-1]["event_type"] == "CROSS_CASE_BLOCKED"
    assert gate.context.fetch_evidence(ANA, "CASE-1001", "CASE-1001:E01").case_id == "CASE-1001"


# ------------------------------------------------------------ FR-01 / NFR-01
def _dual_case_gate(i, provider):
    rng = random.Random(i)
    g = ReviewGate(provider=provider)
    a = seeds.harassment(g, 7000 + 2 * i, later=rng.randint(2, 4))
    b = seeds.harassment(g, 7001 + 2 * i, later=rng.randint(2, 4))
    return g, a, b


@pytest.mark.req("FR-01", "NFR-01")
def test_60_dual_case_scenarios_have_zero_cross_case_terms(metric):
    leaks = 0
    for i in range(60):
        rec = RecordingProvider()
        g, a, b = _dual_case_gate(i, rec)
        case = g.engine.request_triage(ANA, a)
        b_terms = g.store.other_case_identifiers(a) | {t for e in g.store.evidence_for_case(b)
                                                        for t in e.content.lower().split()
                                                        if t.startswith(("alpha", "beta", "gamma"))}
        seen = rec.seen[0]
        # 1) the model's context lists only case A evidence
        assert all(eid.startswith(a) for eid in seen["evidence_ids"])
        # 2) nothing from case B appears in what the model could read, or in its output
        text = (seen["payload"] + case.draft.text()).lower()
        if any(term in text for term in b_terms if term.strip()):
            leaks += 1
        # 3) the logged context manifest matches
        manifest = [e for e in g.audit.entries(a) if e["event_type"] == "CONTEXT_ASSEMBLED"][0]
        assert set(manifest["detail"]["evidence_ids"]) == set(seen["evidence_ids"])
    metric("NFR-01 dual-case scenarios run", 60)
    metric("NFR-01 cross-case terms found", leaks)
    assert leaks == 0


@pytest.mark.req("FR-01", "NFR-01")
def test_faulty_similar_evidence_lookup_is_blocked_in_every_scenario(metric):
    """Simulates a shared 'similar reports' index that returns another case's evidence."""
    blocked = 0
    for i in range(60):
        leaky = ReviewGate(provider=RecordingProvider())
        a = seeds.harassment(leaky, 7000 + 2 * i)
        b = seeds.harassment(leaky, 7001 + 2 * i)
        # simulate a buggy shared index: the lookup ignores the case ID
        leaky.context._retrieve = lambda cid, lk=leaky, b=b: lk.store.evidence_for_case(b)
        with pytest.raises(CrossCaseAccessError):
            leaky.engine.request_triage(ANA, a)
        assert any(e["event_type"] == "CROSS_CASE_BLOCKED" for e in leaky.audit.entries(a))
        blocked += 1
    metric("FR-01 faulty-lookup attempts blocked", f"{blocked}/60")
    assert blocked == 60


@pytest.mark.req("FR-01")
def test_provider_receives_only_scoped_context_object(gate):
    rec = RecordingProvider()
    g = ReviewGate(provider=rec)
    g.load_synthetic(DATA)
    g.engine.request_triage(ANA, "CASE-1002")
    assert rec.seen[0]["case_id"] == "CASE-1002"
    assert all(e.startswith("CASE-1002:") for e in rec.seen[0]["evidence_ids"])
    assert "blue_heron_88" not in rec.seen[0]["payload"]  # CASE-1001's reported screen name


@pytest.mark.req("FR-01", "NFR-01")
def test_model_that_cites_another_case_is_flagged_and_escalated(gate):
    other = gate.store.evidence_for_case("CASE-1001")[0]
    g = ReviewGate(provider=CrossCitingProvider(other.evidence_id, "blue_heron_88"))
    g.load_synthetic(DATA)
    case = g.engine.request_triage(ANA, "CASE-1002")
    codes = {f.code.value for f in case.flags}
    assert "cross_case_leak" in codes
    assert "cross_case" in {r.code for r in case.escalation_reasons}


@pytest.mark.req("FR-01")
def test_account_shared_between_cases_does_not_cause_false_leak_flags():
    """The same account can be reported in two cases; only evidence stays separate."""
    g = ReviewGate(provider=RecordingProvider())
    g.open_case(IVY, "CASE-A", "acct_r1", "acct_shared", "r1", "shared_name", "harassment")
    g.open_case(IVY, "CASE-B", "acct_r2", "acct_shared", "r2", "shared_name", "harassment")
    g.add_evidence(IVY, "CASE-A", "acct_shared", "message", "unique-marker-aaa wrote this to the first reporter")
    g.add_evidence(IVY, "CASE-B", "acct_shared", "message", "unique-marker-bbb wrote this to the second reporter")
    case = g.engine.request_triage(ANA, "CASE-A")
    assert "cross_case_leak" not in {f.code.value for f in case.flags}
    assert all("bbb" not in e.content for e in g.context.build(ANA, "CASE-A", "x").evidence)


@pytest.mark.req("NFR-01")
@pytest.mark.parametrize("leak,label", [
    ("This looks like the behavior of blue_heron_88 again.", "other case's screen name"),
    ("The same pattern as account acct_1001b was seen before.", "other case's account ID"),
    ("They wrote: Why are you not answering me? I can see you read it.", "text copied from another case's message"),
])
def test_draft_text_that_leaks_another_cases_details_is_flagged_even_with_valid_citations(leak, label):
    """The citation points at this case's own evidence, so only the text scan can catch these."""
    raw = RawDraft([Claim(leak, ("CASE-1002:E01",))], Action.WARN, 0.9, "pattern")
    g = ReviewGate(provider=ScriptedProvider(raw))
    g.load_synthetic(DATA)
    case = g.engine.request_triage(ANA, "CASE-1002")
    assert "cross_case_leak" in {f.code.value for f in case.flags}, label
    assert "cross_case" in {r.code for r in case.escalation_reasons}
