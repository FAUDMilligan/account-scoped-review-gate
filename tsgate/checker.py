"""Layer 4 - Checking: Confidence & Consistency Checker (FR-03, FR-04, FR-05, NFR-01).

The checker never edits or "fixes" a draft. It only attaches flags. It is
trusted code that runs outside the model, so it also protects against a
provider that fabricates, mis-cites or leaks.

Checks:
  * citation coverage and resolvability (FR-03)
  * quotes that do not appear in the cited evidence
  * other-case identifiers or copied text in the draft (cross-case leakage)
  * contradictions between evidence items (FR-04)
  * missing evidence for the recommended action (FR-05)
  * low confidence, and irreversible actions recommended on weak evidence
"""
from __future__ import annotations

import re
from collections import defaultdict

from . import plain
from .context import ScopedContext
from .models import (
    IRREVERSIBLE, Action, Draft, Flag, FlagCode,
)

CONFIDENCE_FLOOR = 0.75
ESTIMATE_CONFIDENCE_FLOOR = 0.6
ADULT_AGE = 18
SHINGLE_WORDS = 6

_AGE_FACTS = {"stated_age", "doc_age", "estimate_low", "estimate_high",
              "estimate_confidence", "verified_age"}
_TOKEN = re.compile(r"[\w:.\-]+")


def _shingles(text: str, n: int = SHINGLE_WORDS) -> set:
    words = re.findall(r"[a-z0-9']+", text.lower())
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


class ConfidenceConsistencyChecker:
    def __init__(self, store):
        self._store = store

    def check(self, draft: Draft, ctx: ScopedContext) -> list:
        if draft.status != "ok":
            return [Flag(FlagCode.PROVIDER_FAILURE, "high",
                         plain.flag_message(FlagCode.PROVIDER_FAILURE))]

        flags: list = []
        flags += self._citations(draft, ctx)
        flags += self._cross_case(draft, ctx)
        contradiction_flags, age_gap_flags, resolved = self._evidence_consistency(draft, ctx)
        flags += contradiction_flags + age_gap_flags + resolved
        flags += self._unsupported_action(draft, ctx)

        if draft.confidence < CONFIDENCE_FLOOR:
            flags.append(Flag(FlagCode.LOW_CONFIDENCE, "warning",
                              plain.flag_message(FlagCode.LOW_CONFIDENCE,
                                                 confidence=f"{draft.confidence:.2f}")))

        weak = any(f.severity in ("warning", "high") and f.code != FlagCode.RESOLVED_DISCREPANCY
                   for f in flags)
        if draft.recommended_action in IRREVERSIBLE and weak:
            flags.append(Flag(
                FlagCode.IRREVERSIBLE_ON_WEAK_EVIDENCE, "high",
                plain.flag_message(FlagCode.IRREVERSIBLE_ON_WEAK_EVIDENCE,
                                   action=plain.ACTION_LABEL[draft.recommended_action])))
        return flags

    # ---- FR-03: citations ---------------------------------------------------
    def _citations(self, draft, ctx) -> list:
        flags = []
        for claim in draft.claims:
            if not claim.citations:
                flags.append(Flag(FlagCode.UNCITED_CLAIM, "high",
                                  plain.flag_message(FlagCode.UNCITED_CLAIM, text=claim.text)))
                continue
            bad = [c for c in claim.citations if ctx.get(c) is None]
            elsewhere = [c for c in bad if self._store.get_evidence(c) is not None]
            if elsewhere:
                flags.append(Flag(FlagCode.CROSS_CASE_LEAK, "high",
                                  plain.flag_message(FlagCode.CROSS_CASE_LEAK,
                                                     terms=", ".join(elsewhere)),
                                  tuple(elsewhere)))
            if bad:
                flags.append(Flag(FlagCode.UNRESOLVABLE_CITATION, "high",
                                  plain.flag_message(FlagCode.UNRESOLVABLE_CITATION,
                                                     ids=", ".join(bad)),
                                  tuple(bad)))
            if claim.quote:
                cited = [ctx.get(c) for c in claim.citations if ctx.get(c) is not None]
                if cited and not any(claim.quote.lower() in e.content.lower() for e in cited):
                    flags.append(Flag(FlagCode.UNSUPPORTED_QUOTE, "high",
                                      plain.flag_message(FlagCode.UNSUPPORTED_QUOTE,
                                                         ids=", ".join(claim.citations)),
                                      tuple(claim.citations)))
        return flags

    # ---- cross-case leakage -------------------------------------------------
    def _cross_case(self, draft, ctx) -> list:
        other = self._store.other_case_identifiers(ctx.case_id)
        other -= self._store.own_case_identifiers(ctx.case_id)  # accounts can span cases
        text = draft.text().lower()
        hits = sorted(set(_TOKEN.findall(text)) & other)

        draft_shingles = _shingles(draft.text())
        if draft_shingles:
            for other_text in self._store.other_case_texts(ctx.case_id):
                if draft_shingles & _shingles(other_text):
                    hits.append("copied text from another case")
                    break
        if not hits:
            return []
        return [Flag(FlagCode.CROSS_CASE_LEAK, "high",
                     plain.flag_message(FlagCode.CROSS_CASE_LEAK, terms=", ".join(hits)))]

    # ---- FR-04 / FR-05: contradictions and gaps -----------------------------
    def _evidence_consistency(self, draft, ctx):
        contradictions, gaps, resolved = [], [], []
        by_account = defaultdict(list)
        for e in ctx.evidence:
            by_account[e.account_id].append(e)

        for account, items in by_account.items():
            stated = self._fact(items, "profile", "stated_age")
            doc = self._fact(items, "id_document", "doc_age")
            verified = self._fact(items, "secondary_verification", "verified_age")
            est = next((e for e in items if e.kind == "age_estimate"
                        and "estimate_low" in e.facts), None)
            problems = []
            ids = []
            if stated and doc and stated[0] != doc[0]:
                problems.append(f"the profile age ({stated[0]}) differs from the ID document age ({doc[0]})")
                ids += [stated[1], doc[1]]
            known = [a for a in (stated, doc) if a]
            if est and known and est.facts["estimate_low"] < ADULT_AGE <= min(a[0] for a in known):
                problems.append(
                    f"the facial age estimate ({est.facts['estimate_low']} to {est.facts['estimate_high']}) "
                    f"includes ages under {ADULT_AGE}, while the recorded age is {min(a[0] for a in known)}")
                ids.append(est.evidence_id)

            settled = (verified is not None and verified[0] >= ADULT_AGE
                       and all(a[0] == verified[0] for a in known))
            if problems:
                if settled:
                    resolved.append(Flag(
                        FlagCode.RESOLVED_DISCREPANCY, "info",
                        plain.flag_message(FlagCode.RESOLVED_DISCREPANCY, detail="; ".join(problems)),
                        tuple(ids + [verified[1]]), topic="age"))
                else:
                    contradictions.append(Flag(
                        FlagCode.CONTRADICTION, "high",
                        plain.flag_message(FlagCode.CONTRADICTION, detail="; ".join(problems)),
                        tuple(ids), topic="age"))

            if est and not settled and est.facts.get("estimate_confidence", 1) < ESTIMATE_CONFIDENCE_FLOOR:
                gaps.append(Flag(
                    FlagCode.MISSING_EVIDENCE, "high",
                    plain.flag_message(FlagCode.MISSING_EVIDENCE,
                                       detail="no high-confidence age check is on file"),
                    (est.evidence_id,), topic="age"))

            # generic fact contradictions (e.g. city, who made first contact)
            seen = {}
            for e in items:
                for k, v in e.facts.items():
                    if k in _AGE_FACTS:
                        continue
                    if k in seen and seen[k][0] != v:
                        contradictions.append(Flag(
                            FlagCode.CONTRADICTION, "high",
                            plain.flag_message(
                                FlagCode.CONTRADICTION,
                                detail=f"'{k.replace('_', ' ')}' is '{seen[k][0]}' in one item and '{v}' in another"),
                            (seen[k][1], e.evidence_id)))
                    seen.setdefault(k, (v, e.evidence_id))

        # facts that are not tied to one account (e.g. a reporter statement vs a log)
        seen = {}
        for e in ctx.evidence:
            for k, v in e.facts.items():
                if k in _AGE_FACTS or not k.startswith("shared_"):
                    continue
                if k in seen and seen[k][0] != v:
                    contradictions.append(Flag(
                        FlagCode.CONTRADICTION, "high",
                        plain.flag_message(
                            FlagCode.CONTRADICTION,
                            detail=f"'{k[7:].replace('_', ' ')}' is '{seen[k][0]}' in one item and '{v}' in another"),
                        (seen[k][1], e.evidence_id)))
                seen.setdefault(k, (v, e.evidence_id))

        # age-related case with no ID document or secondary check at all
        reported_items = by_account.get(ctx.reported_account, [])
        has_age_proof = any(e.kind in ("id_document", "secondary_verification") for e in reported_items)
        if ctx.category == "suspected_underage" and not has_age_proof:
            gaps.append(Flag(
                FlagCode.MISSING_EVIDENCE, "high",
                plain.flag_message(FlagCode.MISSING_EVIDENCE,
                                   detail="no ID verification document is on file for the reported account"),
                topic="age"))
        return contradictions, gaps, resolved

    @staticmethod
    def _fact(items, kind, key):
        for e in items:
            if e.kind == kind and key in e.facts:
                return e.facts[key], e.evidence_id
        return None

    # ---- FR-05: action with nothing behind it -------------------------------
    def _unsupported_action(self, draft, ctx) -> list:
        if draft.recommended_action in (Action.WARN, Action.SUSPEND_7D, Action.BAN, Action.REFER_LE):
            cited = {c for claim in draft.claims for c in claim.citations if ctx.get(c)}
            if not cited:
                return [Flag(FlagCode.MISSING_EVIDENCE, "high",
                             plain.flag_message(
                                 FlagCode.MISSING_EVIDENCE,
                                 detail="no evidence in this case supports the recommended action"))]
        return []
