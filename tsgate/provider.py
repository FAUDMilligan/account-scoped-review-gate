"""AI Model Provider interface and the default offline provider.

The architecture treats the model as an external dependency that may only
propose a draft. ``TriageProvider`` is that boundary. A provider receives a
``ScopedContext`` and nothing else, and returns a ``RawDraft``.

``RuleBasedProvider`` is a deterministic stand-in so the prototype runs with no
network access, no API key and reproducible results. It is NOT a language model
and makes no claim about model accuracy. The validated contribution of this
project is the set of controls around the provider (scoping, citations,
checking, human review, audit), which behave the same for any provider.
``llm_provider.LocalLLMProvider`` shows how a self-hosted model plugs in.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from . import signals
from .context import ScopedContext
from .models import Action, Claim, SEVERITY


@dataclass
class RawDraft:
    claims: list = field(default_factory=list)  # list[Claim]
    recommended_action: Action = Action.NO_ACTION
    confidence: float = 0.5
    rationale: str = ""


class TriageProvider(Protocol):
    name: str

    def draft(self, ctx: ScopedContext) -> RawDraft: ...


class RuleBasedProvider:
    name = "rule-based-standin"

    def draft(self, ctx: ScopedContext) -> RawDraft:
        claims: list = []
        action = Action.NO_ACTION
        confidence = 0.55
        matched: list = []

        def raise_action(candidate: Action, conf: float) -> None:
            nonlocal action, confidence
            if SEVERITY[candidate] > SEVERITY[action]:
                action, confidence = candidate, conf

        msgs = [e for e in ctx.evidence if e.kind in ("message", "screenshot")]
        reported = [e for e in msgs if e.account_id == ctx.reported_account]
        tagged = {e.evidence_id: signals.scan(e.content) for e in msgs}

        # --- message-based signals -------------------------------------------
        for tag, text, act, conf in (
            ("threat", "A message appears to threaten another person.", Action.BAN, 0.85),
            ("self_harm", "A message mentions self-harm.", Action.NO_ACTION, 0.6),
            ("scam", "A message from the reported account asks for money or gift cards.",
             Action.SUSPEND_7D, 0.72),
            ("minor_disclosure", "A message may say the sender is under 18.",
             Action.NO_ACTION, 0.5),
        ):
            items = [e for e in (reported if tag in ("scam", "minor_disclosure") else msgs)
                     if tag in tagged[e.evidence_id]]
            if items:
                matched.append(tag)
                claims.append(Claim(text, tuple(e.evidence_id for e in items),
                                    signals.first_match(items[0].content, tag)))
                raise_action(act, conf)

        # --- harassment: contact continued after a stop request ---------------
        stops = [e for e in msgs
                 if e.account_id == ctx.reporter_account and "stop_request" in tagged[e.evidence_id]]
        if stops:
            first_stop = ctx.evidence_ids().index(stops[0].evidence_id)
            later = [e for e in reported if ctx.evidence_ids().index(e.evidence_id) > first_stop]
            if len(later) >= 2:
                matched.append("contact_after_stop_request")
                cites = (stops[0].evidence_id,) + tuple(e.evidence_id for e in later)
                claims.append(Claim(
                    f"The reporter asked for contact to stop, and {len(later)} later "
                    f"messages from the reported account continued.", cites))
                raise_action(Action.WARN, 0.8)

        # --- age evidence (structured facts, per account) ---------------------
        for e in ctx.evidence:
            f = e.facts
            if e.kind == "profile" and "stated_age" in f:
                claims.append(Claim(f"The profile states an age of {f['stated_age']}.",
                                    (e.evidence_id,)))
            elif e.kind == "id_document" and "doc_age" in f:
                claims.append(Claim(f"The ID document shows an age of {f['doc_age']}.",
                                    (e.evidence_id,)))
            elif e.kind == "age_estimate" and "estimate_low" in f:
                claims.append(Claim(
                    f"The facial age estimate is {f['estimate_low']} to {f['estimate_high']} "
                    f"with confidence {f['estimate_confidence']}.", (e.evidence_id,)))
            elif e.kind == "secondary_verification" and "verified_age" in f:
                claims.append(Claim(
                    f"A secondary identity check confirmed an age of {f['verified_age']}.",
                    (e.evidence_id,)))

        if not matched and not claims:
            claims.append(Claim(
                f"No submitted item matched a policy-violation pattern "
                f"({len(ctx.evidence)} items reviewed).",
                tuple(ctx.evidence_ids())))
        elif not matched:
            confidence = min(confidence, 0.55)

        return RawDraft(
            claims=claims,
            recommended_action=action,
            confidence=confidence,
            rationale=("Rule-based stand-in. Patterns matched: "
                       + (", ".join(matched) if matched else "none") + "."),
        )
