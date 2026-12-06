"""Layer 3 - AI-Assisted Processing.

The assistant turns a ``ScopedContext`` into a candidate ``Draft``. It never
changes a case, never executes anything, and only ever sees the scoped context.
If the provider fails, the failure is logged and a draft marked "unavailable"
is returned so the case still reaches a human.
"""
from __future__ import annotations

from .context import ScopedContext
from .models import Draft, utcnow_iso


class AITriageAssistant:
    def __init__(self, provider, audit):
        self._provider = provider
        self._audit = audit

    def draft(self, actor, ctx: ScopedContext) -> Draft:
        try:
            raw = self._provider.draft(ctx)
            draft = Draft(
                case_id=ctx.case_id,
                request_id=ctx.request_id,
                claims=list(raw.claims),
                recommended_action=raw.recommended_action,
                confidence=float(raw.confidence),
                rationale=raw.rationale,
                provider_name=getattr(self._provider, "name", "unknown"),
                created_at=utcnow_iso(),
            )
            self._audit.append(
                "AI_DRAFTED", actor.actor_id, actor.role.value, case_id=ctx.case_id,
                detail={"request_id": ctx.request_id, "provider": draft.provider_name,
                        "claims": len(draft.claims),
                        "recommended_action": draft.recommended_action.value,
                        "confidence": draft.confidence},
            )
        except Exception as exc:  # any provider failure must still reach a human
            draft = Draft(
                case_id=ctx.case_id,
                request_id=ctx.request_id,
                claims=[],
                recommended_action=None,
                confidence=0.0,
                rationale="",
                provider_name=getattr(self._provider, "name", "unknown"),
                status="unavailable",
                error=f"{type(exc).__name__}: {exc}",
                created_at=utcnow_iso(),
            )
            self._audit.append(
                "PROVIDER_FAILURE", actor.actor_id, actor.role.value, case_id=ctx.case_id,
                detail={"request_id": ctx.request_id, "error": draft.error},
            )
        return draft
