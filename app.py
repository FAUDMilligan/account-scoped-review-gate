"""Analyst console for the Account-Scoped Review Gate (Flask).

Run:  flask --app app run        (or: python app.py)

The console is a thin layer. Every rule (roles, scoping, flags, the review
gate, the audit log) lives in the ``tsgate`` package and is enforced there, so
a request that skips this UI hits the same checks.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from flask import (
    Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for,
)

from tsgate import DEMO_ACTORS, Action, Disposition, FlagCode, PolicyDecisionType, ReviewGate
from tsgate.errors import GateError, PermissionDenied
from tsgate.models import Role, SEVERITY
from tsgate.plain import ACTION_LABEL
from tsgate.system import provider_from_env

DATA_FILE = Path(__file__).parent / "data" / "synthetic_cases.json"
ENFORCEMENT_ACTIONS = [a for a in Action]


def build_gate(provider=None) -> ReviewGate:
    gate = ReviewGate(provider=provider or provider_from_env())
    gate.load_synthetic(str(DATA_FILE))
    return gate


def create_app(gate: ReviewGate = None) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("TSGATE_SECRET_KEY") or secrets.token_hex(32)
    app.config["GATE_HOLDER"] = {"gate": gate or build_gate()}

    def G() -> ReviewGate:
        return app.config["GATE_HOLDER"]["gate"]

    # ---- session / CSRF ----------------------------------------------------------
    def current_actor():
        return DEMO_ACTORS.get(session.get("actor_id"))

    def csrf_token() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return session["csrf"]

    @app.before_request
    def protect():
        if request.method == "POST":
            if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "x")):
                abort(400, "Missing or invalid form token.")
        if request.endpoint in (None, "static", "login", "healthz", "audit_modify"):
            return None
        if current_actor() is None:
            return redirect(url_for("login"))
        return None

    @app.context_processor
    def inject():
        return {"actor": current_actor(), "csrf_token": csrf_token, "Role": Role,
                "ACTION_LABEL": ACTION_LABEL, "Action": Action, "SEVERITY": SEVERITY}

    @app.template_filter("anchor")
    def anchor(value: str) -> str:
        return "ev-" + value.replace(":", "-")

    @app.template_filter("pretty")
    def pretty(value) -> str:
        return str(getattr(value, "value", value)).replace("_", " ")

    def guarded(fn):
        """Turn gate errors into a visible message instead of a crash."""
        def wrapper(*a, **kw):
            try:
                return fn(*a, **kw)
            except PermissionDenied as exc:
                return render_template("error.html", message=str(exc)), 403
            except GateError as exc:
                flash(str(exc), "error")
                if "case_id" in kw:
                    return redirect(url_for("case_view", case_id=kw["case_id"]))
                return redirect(url_for("intake" if request.endpoint == "intake" else "queue"))
        wrapper.__name__ = fn.__name__
        return wrapper

    # ---- pages ---------------------------------------------------------------------
    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok", provider=G().assistant._provider.name)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            who = request.form.get("actor_id", "")
            if who in DEMO_ACTORS:
                session["actor_id"] = who
                return redirect(url_for("home"))
            flash("Pick one of the demo users.", "error")
        return render_template("login.html", users=DEMO_ACTORS.values())

    @app.post("/logout")
    def logout():
        session.pop("actor_id", None)
        return redirect(url_for("login"))

    @app.get("/")
    def home():
        role = current_actor().role
        if role == Role.INTAKE_AGENT:
            return redirect(url_for("intake"))
        if role == Role.ADMIN:
            return redirect(url_for("audit"))
        return redirect(url_for("queue"))

    @app.get("/queue")
    @guarded
    def queue():
        flag = request.args.get("flag") or None
        code = FlagCode(flag) if flag in {f.value for f in FlagCode} else None
        items = G().engine.review_queue(current_actor(), code)
        cases = G().engine.list_cases(current_actor())
        return render_template("queue.html", items=items, cases=cases,
                               flag_codes=[f for f in FlagCode], selected=flag)

    @app.get("/case/<case_id>")
    @guarded
    def case_view(case_id):
        g, who = G(), current_actor()
        case = g.engine.get_case(who, case_id)
        evidence = g.store.evidence_for_case(case_id)
        names = dict(g.store.get_case_row(case_id))
        history = g.audit.entries(case_id)
        return render_template("case.html", case=case, evidence=evidence, names=names,
                               history=history, enforcement=ENFORCEMENT_ACTIONS,
                               policy_types=list(PolicyDecisionType))

    @app.post("/case/<case_id>/triage")
    @guarded
    def triage(case_id):
        G().engine.request_triage(current_actor(), case_id)
        flash("AI draft prepared. It is a recommendation only. A person must decide.", "info")
        return redirect(url_for("case_view", case_id=case_id))

    @app.post("/case/<case_id>/decide")
    @guarded
    def decide(case_id):
        f = request.form
        final = f.get("final_action") or None
        G().engine.decide(
            current_actor(), case_id, Disposition(f.get("disposition", "")),
            final_action=Action(final) if final else None,
            note=f.get("note", ""), acknowledge_flags=f.get("ack") == "on")
        flash("Decision recorded in the audit log.", "info")
        return redirect(url_for("case_view", case_id=case_id))

    @app.post("/case/<case_id>/policy")
    @guarded
    def policy(case_id):
        f = request.form
        final = f.get("final_action") or None
        G().engine.policy_decide(
            current_actor(), case_id, PolicyDecisionType(f.get("decision", "")),
            final_action=Action(final) if final else None, note=f.get("note", ""))
        flash("Policy Lead decision recorded. The case returns to the analyst.", "info")
        return redirect(url_for("case_view", case_id=case_id))

    @app.post("/case/<case_id>/execute")
    @guarded
    def execute(case_id):
        action = G().engine.execute(current_actor(), case_id)
        flash(f"Executed: {ACTION_LABEL[action]}. Notices were queued.", "info")
        return redirect(url_for("case_view", case_id=case_id))

    @app.post("/case/<case_id>/close")
    @guarded
    def close(case_id):
        G().engine.close_without_action(current_actor(), case_id, request.form.get("note", ""))
        flash("Case closed. No action was taken.", "info")
        return redirect(url_for("queue"))

    @app.route("/intake", methods=["GET", "POST"])
    @guarded
    def intake():
        if request.method == "POST":
            f = request.form
            facts = None
            age = f.get("verified_age", "").strip()
            if age.isdigit() and f.get("kind") == "secondary_verification":
                facts = {"verified_age": int(age)}
            ev = G().add_evidence(current_actor(), f.get("case_id", "").strip(),
                                  f.get("account_id", "").strip(), f.get("kind", ""),
                                  f.get("content", ""), facts)
            flash(f"Saved as {ev.evidence_id}.", "info")
            return redirect(url_for("intake"))
        rows = [dict(G().store.get_case_row(c)) for c in G().store.case_ids()]
        return render_template("intake.html", cases=rows)

    @app.get("/audit")
    @guarded
    def audit():
        who = current_actor()
        G().authz.require(who, "view_audit")
        case_id = request.args.get("case") or None
        ok, bad = G().audit.verify_chain()
        return render_template("audit.html", entries=G().audit.entries(case_id),
                               chain_ok=ok, bad_seq=bad, case_filter=case_id)

    @app.route("/api/audit/<int:seq>", methods=["PUT", "PATCH", "DELETE"], endpoint="audit_modify")
    def audit_modify(seq):
        who = current_actor()
        if who is None:
            return jsonify(error="login required"), 401
        try:
            G().audit_edit_attempt(who, seq, request.method.lower())
        except GateError as exc:
            return jsonify(error=str(exc)), 403
        return jsonify(error="unreachable"), 500

    @app.post("/admin/reset")
    @guarded
    def reset():
        G().authz.require(current_actor(), "reset_demo")
        app.config["GATE_HOLDER"]["gate"] = build_gate(G().assistant._provider)
        flash("Demo reset. A fresh database and audit log were created.", "info")
        return redirect(url_for("audit"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=False)
