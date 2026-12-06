"""Wiring: builds one complete review gate (all six layers plus the audit log).

    gate = ReviewGate()                     # offline rule-based provider
    gate = ReviewGate(provider=my_provider) # any TriageProvider
"""
from __future__ import annotations

import json
import os
from typing import Optional

from .approvals import ApprovalRegistry
from .audit import AuditLog
from .checker import ConfidenceConsistencyChecker
from .context import ContextPreparationService
from .errors import ImmutableLogError
from .executor import EnforcementActionExecutor, NotificationService, SimulatedAccountSystem
from .iam import Actor, Authorizer
from .intake import ReportIntakeService
from .llm_provider import LocalLLMProvider
from .models import Role
from .provider import RuleBasedProvider
from .store import Store
from .triage import AITriageAssistant
from .workflow import ReviewWorkflowEngine

DEMO_ACTORS = {
    "intake_ivy": Actor("intake_ivy", Role.INTAKE_AGENT),
    "analyst_ana": Actor("analyst_ana", Role.ANALYST),
    "analyst_ben": Actor("analyst_ben", Role.ANALYST),
    "lead_lee": Actor("lead_lee", Role.POLICY_LEAD),
    "admin_ada": Actor("admin_ada", Role.ADMIN),
}


def provider_from_env():
    """TSGATE_PROVIDER=rules (default) or local_llm (loopback only)."""
    choice = os.environ.get("TSGATE_PROVIDER", "rules")
    if choice == "local_llm":
        return LocalLLMProvider(
            base_url=os.environ.get("TSGATE_LLM_URL", "http://127.0.0.1:11434"),
            model=os.environ.get("TSGATE_LLM_MODEL", "llama3"),
        )
    return RuleBasedProvider()


class ReviewGate:
    def __init__(self, provider=None, db_path: str = ":memory:", retriever=None,
                 monotonic=None):
        self.store = Store(db_path)
        self.audit = AuditLog(self.store)
        self.authz = Authorizer(self.audit)
        self.registry = ApprovalRegistry()
        self.intake = ReportIntakeService(self.store, self.audit, self.authz)
        self.context = ContextPreparationService(self.store, self.audit, retriever)
        self.assistant = AITriageAssistant(provider or RuleBasedProvider(), self.audit)
        self.checker = ConfidenceConsistencyChecker(self.store)
        self.notifications = NotificationService(self.audit, self.registry)
        self.accounts = SimulatedAccountSystem(self.audit, self.registry)
        self.executor = EnforcementActionExecutor(self.audit, self.authz, self.accounts,
                                                  self.notifications)
        kwargs = {"monotonic": monotonic} if monotonic else {}
        self.engine = ReviewWorkflowEngine(
            self.store, self.audit, self.authz, self.context, self.assistant,
            self.checker, self.registry, self.executor, self.notifications, **kwargs)

    # ---- convenience wrappers --------------------------------------------------
    def open_case(self, actor, case_id, reporter_account, reported_account,
                  reporter_name, reported_name, category) -> None:
        self.intake.open_case(actor, case_id, reporter_account, reported_account,
                              reporter_name, reported_name, category)
        self.engine.register_case(case_id)

    def add_evidence(self, actor, case_id, account_id, kind, content, facts=None):
        return self.intake.add_evidence(actor, case_id, account_id, kind, content, facts)

    def audit_edit_attempt(self, actor, seq: int, action: str = "edit") -> None:
        """The only 'edit' surface for the log: it always refuses and records the attempt."""
        self.audit.append("AUDIT_MODIFICATION_DENIED", actor.actor_id, actor.role.value,
                          detail={"seq": seq, "attempted": action})
        raise ImmutableLogError("Audit-log entries cannot be edited or deleted.")

    def load_synthetic(self, path: str, intake_actor: Optional[Actor] = None) -> list:
        """Load synthetic cases from JSON. Returns the loaded case IDs."""
        actor = intake_actor or DEMO_ACTORS["intake_ivy"]
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        loaded = []
        for c in data["cases"]:
            accounts = {"reporter": c["reporter"]["account"], "reported": c["reported"]["account"]}
            self.open_case(actor, c["case_id"], accounts["reporter"], accounts["reported"],
                           c["reporter"]["name"], c["reported"]["name"], c["category"])
            for item in c["evidence"]:
                self.add_evidence(actor, c["case_id"], accounts[item["account"]],
                                  item["kind"], item["content"], item.get("facts"))
            loaded.append(c["case_id"])
        return loaded

    def held_back_evidence(self, path: str, case_id: str) -> list:
        """Evidence the demo adds later (e.g. a secondary identity check)."""
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        for c in data["cases"]:
            if c["case_id"] == case_id:
                return c.get("held_back", [])
        return []
