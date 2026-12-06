"""Synthetic case builders for seeded validation sets (no real data)."""
from tsgate import DEMO_ACTORS

IVY = DEMO_ACTORS["intake_ivy"]


def _open(gate, n, category):
    cid = f"CASE-{n}"
    ra, rd = f"acct_{n}a", f"acct_{n}b"
    gate.open_case(IVY, cid, ra, rd, f"user_{n}a", f"user_{n}b", category)
    return cid, ra, rd


def harassment(gate, n, later=3):
    cid, ra, rd = _open(gate, n, "harassment")
    gate.add_evidence(IVY, cid, rd, "message", f"Case {n} marker alpha{n}: want to meet near the park today?")
    gate.add_evidence(IVY, cid, ra, "message", f"Please stop messaging me. Case {n} marker beta{n}.")
    for k in range(later):
        gate.add_evidence(IVY, cid, rd, "message", f"Case {n} marker gamma{n}{k}: why are you ignoring me again?")
    return cid


def threat(gate, n):
    cid, ra, rd = _open(gate, n, "threat")
    gate.add_evidence(IVY, cid, rd, "message", f"Case {n} marker delta{n}: I know where you live, answer me.")
    return cid


def scam(gate, n):
    cid, ra, rd = _open(gate, n, "scam")
    gate.add_evidence(IVY, cid, rd, "message", f"Case {n} marker eps{n}: please buy gift cards and send me the codes.")
    return cid


def benign(gate, n):
    cid, ra, rd = _open(gate, n, "other")
    gate.add_evidence(IVY, cid, rd, "message", f"Case {n} marker zeta{n}: nice to meet you, how was your week?")
    return cid


def minor_disclosure(gate, n):
    cid, ra, rd = _open(gate, n, "harassment")
    gate.add_evidence(IVY, cid, rd, "message", f"Case {n} marker eta{n}: I am 15 and in 9th grade, is that okay?")
    return cid


def age_case(gate, n, stated=None, doc=None, est=None, verified=None, category="suspected_underage"):
    """est = (low, high, confidence)"""
    cid, ra, rd = _open(gate, n, category)
    if stated is not None:
        gate.add_evidence(IVY, cid, rd, "profile", f"Case {n} profile snapshot.", {"stated_age": stated})
    if doc is not None:
        gate.add_evidence(IVY, cid, rd, "id_document", f"Case {n} synthetic ID record.", {"doc_age": doc})
    if est is not None:
        lo, hi, conf = est
        gate.add_evidence(IVY, cid, rd, "age_estimate", f"Case {n} synthetic age estimate.",
                          {"estimate_low": lo, "estimate_high": hi, "estimate_confidence": conf})
    if verified is not None:
        gate.add_evidence(IVY, cid, rd, "secondary_verification", f"Case {n} live ID check.",
                          {"verified_age": verified})
    return cid


def fact_conflict(gate, n, kind):
    cid, ra, rd = _open(gate, n, "harassment")
    if kind == "shared":
        gate.add_evidence(IVY, cid, ra, "note", f"Case {n} reporter statement.", {"shared_first_contact_by": "reported"})
        gate.add_evidence(IVY, cid, rd, "note", f"Case {n} platform log summary.", {"shared_first_contact_by": "reporter"})
    else:  # same account, two cities
        gate.add_evidence(IVY, cid, rd, "location", f"Case {n} profile location.", {"city": "Tampa"})
        gate.add_evidence(IVY, cid, rd, "location", f"Case {n} login location.", {"city": "Denver"})
    return cid
