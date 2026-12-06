"""Role-based access control (NFR-08).

The prototype has no real login. The UI lets a demo user pick a role, but the
role check happens here, inside the services, so a request that skips the UI
still hits the same rules. Denied attempts are written to the audit log.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .errors import PermissionDenied
from .models import Role


@dataclass(frozen=True)
class Actor:
    actor_id: str
    role: Role


PERMISSIONS = {
    "open_case": frozenset({Role.INTAKE_AGENT}),
    "add_evidence": frozenset({Role.INTAKE_AGENT}),
    "request_triage": frozenset({Role.ANALYST}),
    "view_case": frozenset({Role.ANALYST, Role.POLICY_LEAD}),
    "view_queue": frozenset({Role.ANALYST, Role.POLICY_LEAD}),
    "decide": frozenset({Role.ANALYST}),
    "escalate": frozenset({Role.ANALYST}),
    "policy_decide": frozenset({Role.POLICY_LEAD}),
    "execute": frozenset({Role.ANALYST, Role.POLICY_LEAD}),
    "view_audit": frozenset({Role.ANALYST, Role.POLICY_LEAD, Role.ADMIN}),
    "reset_demo": frozenset({Role.ADMIN}),
}


class Authorizer:
    def __init__(self, audit):
        self._audit = audit

    def require(self, actor: Actor, permission: str, case_id: Optional[str] = None) -> None:
        allowed = PERMISSIONS.get(permission, frozenset())
        if actor is None or actor.role not in allowed:
            who = actor.actor_id if actor else "anonymous"
            role = actor.role.value if actor else "none"
            self._audit.append(
                "ACCESS_DENIED", who, role, case_id=case_id,
                detail={"permission": permission},
            )
            raise PermissionDenied(
                f"Role '{role}' is not allowed to perform '{permission}'."
            )
