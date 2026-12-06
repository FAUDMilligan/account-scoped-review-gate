"""Deliberately faulty or instrumented AI providers used to test the controls."""
from tsgate.models import Action, Claim
from tsgate.provider import RawDraft, RuleBasedProvider


class RecordingProvider(RuleBasedProvider):
    """Rule-based provider that remembers exactly what it was given."""
    name = "recording"

    def __init__(self):
        self.seen = []

    def draft(self, ctx):
        self.seen.append({
            "case_id": ctx.case_id,
            "evidence_ids": ctx.evidence_ids(),
            "payload": repr(ctx),  # everything the model could read
        })
        return super().draft(ctx)


class ScriptedProvider:
    """Returns whatever RawDraft the test gives it."""
    name = "scripted"

    def __init__(self, raw=None, factory=None):
        self._raw, self._factory = raw, factory

    def draft(self, ctx):
        return self._factory(ctx) if self._factory else self._raw


class FabricatingProvider:
    name = "fabricator"

    def draft(self, ctx):
        first = ctx.evidence_ids()[0]
        return RawDraft(
            [Claim("The reported user is a minor.", ()),
             Claim("They wrote an abusive message.", (first,), "words never written")],
            Action.BAN, 0.97, "confident but unsupported")


class CrossCitingProvider:
    """Cites another case's evidence and repeats its screen name."""
    name = "cross-citer"

    def __init__(self, other_evidence_id, other_name):
        self.other_evidence_id, self.other_name = other_evidence_id, other_name

    def draft(self, ctx):
        return RawDraft(
            [Claim(f"Similar behavior was reported for {self.other_name}.",
                   (self.other_evidence_id,))],
            Action.WARN, 0.9, "pattern match")


class ThreatBlindProvider:
    """A model that misses a threat and recommends no action."""
    name = "threat-blind"

    def draft(self, ctx):
        return RawDraft([Claim("Nothing concerning was found.", tuple(ctx.evidence_ids()))],
                        Action.NO_ACTION, 0.9, "looks fine")


class CrashingProvider:
    name = "crashing"

    def draft(self, ctx):
        raise RuntimeError("model server unreachable")
