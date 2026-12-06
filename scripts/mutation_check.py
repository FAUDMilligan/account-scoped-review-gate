"""Sanity check that the tests have teeth.

Copies the project to a temp folder, breaks one control at a time, and runs the
test suite. Every mutation should make at least one test fail. If a mutation
survives, the tests are not really protecting that control.

    python scripts/mutation_check.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

MUTATIONS = [
    ("FR-01  scoped context: drop the stray-evidence check", "tsgate/context.py",
     "        if stray:", "        if False:"),
    ("FR-02  intake: stop checking the account belongs to the case", "tsgate/intake.py",
     "        if account_id not in (row[\"reporter_account\"], row[\"reported_account\"]):",
     "        if False:"),
    ("FR-03  checker: stop flagging uncited claims", "tsgate/checker.py",
     "            if not claim.citations:", "            if False:"),
    ("NFR-01 checker: stop scanning for other-case terms", "tsgate/checker.py",
     "        flags += self._cross_case(draft, ctx)", "        pass"),
    ("FR-04  checker: stop detecting profile/ID age mismatch", "tsgate/checker.py",
     "            if stated and doc and stated[0] != doc[0]:", "            if False:"),
    ("FR-05  workflow: allow approving flagged drafts without acknowledgement", "tsgate/workflow.py",
     "                and not acknowledge_flags:", "                and False:"),
    ("FR-07  escalation: ignore threats in raw evidence", "tsgate/escalation.py",
     "    if any(signals.scan(e.content) & {\"threat\", \"self_harm\"}", "    if any(set()"),
    ("FR-07  escalation: Policy Lead never required", "tsgate/escalation.py",
     "    if final_action == Action.NO_ACTION:\n        if case.high_stakes",
     "    return True, \"\", None\n    if final_action == Action.NO_ACTION:\n        if case.high_stakes"),
    ("FR-08  store: remove the append-only triggers", "tsgate/store.py",
     "SELECT RAISE(ABORT, 'audit_log is append-only'); END;", "SELECT 1; END;"),
    ("FR-09  sink: account system stops checking the approval record", "tsgate/executor.py",
     "        if not self._registry.verify(case_id, approval_id, action):\n            self._audit.append(\"EXECUTION_BLOCKED\", \"account_system\"",
     "        if False:\n            self._audit.append(\"EXECUTION_BLOCKED\", \"account_system\""),
    ("FR-09  executor: execute from any state", "tsgate/executor.py",
     "        if case.state not in (CaseState.APPROVED, CaseState.MODIFIED):", "        if False:"),
    ("NFR-08 iam: allow every role everything", "tsgate/iam.py",
     "        if actor is None or actor.role not in allowed:", "        if actor is None:"),
]


def run_tests(workdir: Path) -> tuple:
    p = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider"],
                       cwd=workdir, capture_output=True, text=True)
    return p.returncode, p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""


def main() -> int:
    survived = 0
    with tempfile.TemporaryDirectory() as tmp:
        for label, rel, old, new in MUTATIONS:
            work = Path(tmp) / "copy"
            if work.exists():
                shutil.rmtree(work)
            shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(".git", "__pycache__", "docs"))
            target = work / rel
            text = target.read_text(encoding="utf-8")
            if old not in text:
                print(f"SKIPPED (pattern not found): {label}")
                survived += 1
                continue
            target.write_text(text.replace(old, new), encoding="utf-8")  # all occurrences
            code, last = run_tests(work)
            caught = code != 0
            survived += 0 if caught else 1
            print(f"{'CAUGHT  ' if caught else 'SURVIVED'}  {label}   [{last}]")
    print(f"\n{len(MUTATIONS) - survived}/{len(MUTATIONS)} mutations caught")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
