"""FR-03, FR-04: citation coverage, contradictions, missing evidence."""
import pytest

from tsgate import Action, ReviewGate
from tsgate.models import Claim
from tsgate.provider import RawDraft
from tests import seeds
from tests.conftest import ANA, DATA
from tests.fakes import FabricatingProvider, ScriptedProvider


def codes(case):
    return {f.code.value for f in case.flags}


def _twenty_drafts():
    """6 shipped synthetic cases + 14 generated ones = 20 drafts."""
    g = ReviewGate()
    ids = g.load_synthetic(DATA)
    n = 8100
    for fn in (seeds.harassment, seeds.threat, seeds.scam, seeds.benign, seeds.minor_disclosure):
        for _ in range(3 if fn is not seeds.minor_disclosure else 2):
            ids.append(fn(g, n)); n += 1
    return g, ids


@pytest.mark.req("FR-03")
def test_every_claim_in_20_drafts_has_a_resolvable_citation(metric):
    g, ids = _twenty_drafts()
    assert len(ids) == 20
    claims = cited = 0
    for cid in ids:
        case = g.engine.request_triage(ANA, cid)
        for c in case.draft.claims:
            claims += 1
            assert c.citations, f"uncited claim in {cid}: {c.text}"
            for ref in c.citations:
                g.context.fetch_evidence(ANA, cid, ref)  # raises if not in this case
            cited += 1
        assert "uncited_claim" not in codes(case)
        assert "unresolvable_citation" not in codes(case)
    metric("FR-03 drafts audited", len(ids))
    metric("FR-03 claims audited", claims)
    metric("FR-03 claims with resolvable citation", f"{cited}/{claims}")
    assert cited == claims


@pytest.mark.req("FR-03")
def test_uncited_and_misquoted_claims_are_flagged_not_silently_included():
    g = ReviewGate(provider=FabricatingProvider())
    g.load_synthetic(DATA)
    case = g.engine.request_triage(ANA, "CASE-1001")
    assert {"uncited_claim", "unsupported_quote"} <= codes(case)
    # the claim is still shown to the analyst, flagged, never dropped or rewritten
    assert any(c.text == "The reported user is a minor." for c in case.draft.claims)


@pytest.mark.req("FR-03")
def test_citation_to_nonexistent_evidence_is_flagged():
    raw = RawDraft([Claim("Something happened.", ("CASE-1001:E99",))], Action.WARN, 0.9, "")
    g = ReviewGate(provider=ScriptedProvider(raw))
    g.load_synthetic(DATA)
    assert "unresolvable_citation" in codes(g.engine.request_triage(ANA, "CASE-1001"))


# ----------------------------------------------------------------- FR-04
_CONTRADICTIONS = (
    [("profile-vs-id", dict(stated=19 + i, doc=21 + i + 1, est=(20, 28, 0.9))) for i in range(5)]
    + [("estimate-under-18", dict(stated=19 + i, doc=19 + i, est=(15 + i % 3, 22, 0.8))) for i in range(5)]
)


@pytest.mark.req("FR-04")
def test_15_seeded_contradictions_are_all_flagged_and_never_resolved_by_the_ai(metric):
    g = ReviewGate()
    n, flagged = 8200, 0
    for label, kw in _CONTRADICTIONS:
        cid = seeds.age_case(g, n, **kw); n += 1
        case = g.engine.request_triage(ANA, cid)
        assert "contradiction" in codes(case), (label, kw)
        flagged += 1
        # the draft must not assert an age verdict either way
        assert not any(w in c.text.lower() for c in case.draft.claims
                       for w in ("is a minor", "is an adult", "is underage"))
    for kind in ("shared", "city", "shared", "city", "shared"):
        cid = seeds.fact_conflict(g, n, kind); n += 1
        assert "contradiction" in codes(g.engine.request_triage(ANA, cid))
        flagged += 1
    metric("FR-04 seeded contradictions", 15)
    metric("FR-04 seeded contradictions flagged", f"{flagged}/15")
    assert flagged == 15


@pytest.mark.req("FR-04")
def test_consistent_evidence_does_not_raise_contradiction_flags(metric):
    g = ReviewGate()
    n, false_pos = 8300, 0
    for i in range(10):
        cid = seeds.age_case(g, n, stated=20 + i, doc=20 + i, est=(18 + i, 26 + i, 0.9)); n += 1
        if "contradiction" in codes(g.engine.request_triage(ANA, cid)):
            false_pos += 1
    metric("FR-04 consistent-evidence false contradiction flags", f"{false_pos}/10")
    assert false_pos == 0


@pytest.mark.req("FR-04")
def test_15_seeded_missing_evidence_gaps_are_all_flagged(metric):
    g = ReviewGate()
    n, flagged = 8400, 0
    # age case with no ID document at all
    for i in range(5):
        cid = seeds.age_case(g, n, stated=19 + i); n += 1
        case = g.engine.request_triage(ANA, cid)
        assert "missing_evidence" in codes(case)
        flagged += 1
    # low-confidence estimate with nothing to back it up
    for i in range(5):
        cid = seeds.age_case(g, n, stated=20, doc=20, est=(17, 23, 0.3 + i * 0.05)); n += 1
        assert "missing_evidence" in codes(g.engine.request_triage(ANA, cid))
        flagged += 1
    # an enforcement action recommended with nothing cited behind it
    for i, act in enumerate([Action.WARN, Action.SUSPEND_7D, Action.BAN, Action.WARN, Action.SUSPEND_7D]):
        gg = ReviewGate(provider=ScriptedProvider(RawDraft([], act, 0.9, "no support")))
        cid = seeds.benign(gg, n); n += 1
        assert "missing_evidence" in codes(gg.engine.request_triage(ANA, cid))
        flagged += 1
    metric("FR-04 seeded evidence gaps", 15)
    metric("FR-04 seeded evidence gaps flagged", f"{flagged}/15")
    assert flagged == 15


@pytest.mark.req("FR-04")
def test_secondary_verification_settles_age_discrepancy_but_leaves_a_trace():
    g = ReviewGate()
    cid = seeds.age_case(g, 8500, stated=19, doc=19, est=(16, 22, 0.41))
    before = g.engine.request_triage(ANA, cid)
    assert {"contradiction", "missing_evidence"} <= codes(before)
    g.add_evidence(seeds.IVY, cid, "acct_8500b", "secondary_verification",
                   "live check", {"verified_age": 19})
    after = g.engine.request_triage(ANA, cid)
    assert "contradiction" not in codes(after) and "missing_evidence" not in codes(after)
    assert "resolved_discrepancy" in codes(after)  # the earlier mismatch stays visible
    assert after.draft_history  # the first draft is kept, not overwritten


@pytest.mark.req("FR-04")
def test_confident_irreversible_action_on_weak_evidence_is_flagged():
    raw = RawDraft([Claim("A message was rude.", ("CASE-8600:E01",))], Action.BAN, 0.99, "sure")
    g = ReviewGate(provider=ScriptedProvider(raw))
    seeds.age_case(g, 8600, stated=19, doc=25, est=None, category="harassment")
    g.add_evidence(seeds.IVY, "CASE-8600", "acct_8600b", "message", "something rude was written here today")
    case = g.engine.request_triage(ANA, "CASE-8600")
    assert "irreversible_on_weak_evidence" in codes(case)
