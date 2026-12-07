"""The Flask console, exercised over HTTP with the test client (no browser, no network)."""
import re

import pytest

from app import build_gate, create_app


@pytest.fixture
def client():
    app = create_app(build_gate())
    return app.test_client(), app


def token(resp):
    return re.search(r'name="csrf" value="([^"]+)"', resp.get_data(as_text=True)).group(1)


def login(c, who):
    t = token(c.get("/login"))
    return c.post("/login", data={"csrf": t, "actor_id": who}, follow_redirects=True)


def post(c, url, **data):
    page = c.get("/queue") if "login" not in url else c.get("/login")
    return c.post(url, data={"csrf": token(page), **data}, follow_redirects=True)


def flashes(resp):
    return re.findall(r'class="flash [^"]*"[^>]*>([^<]+)<', resp.get_data(as_text=True))


@pytest.mark.req("NFR-08")
def test_pages_require_login(client):
    c, _ = client
    r = c.get("/queue")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


@pytest.mark.req("NFR-08")
def test_post_without_csrf_token_is_rejected(client):
    c, _ = client
    login(c, "analyst_ana")
    assert c.post("/case/CASE-1001/triage", data={}).status_code == 400


@pytest.mark.req("NFR-08")
def test_roles_see_only_what_they_are_allowed_to(client):
    c, _ = client
    login(c, "intake_ivy")
    assert c.get("/case/CASE-1001").status_code == 403
    assert c.get("/queue").status_code == 403
    login(c, "admin_ada")
    assert c.get("/case/CASE-1001").status_code == 403
    assert c.get("/audit").status_code == 200


@pytest.mark.req("FR-05", "FR-06", "FR-09")
def test_full_happy_path_over_http(client):
    c, app = client
    login(c, "analyst_ana")
    r = post(c, "/case/CASE-1001/triage")
    assert "Suggested action" in r.get_data(as_text=True) and "a warning" in r.get_data(as_text=True)
    r = post(c, "/case/CASE-1001/execute")
    assert "No approved decision" in " ".join(flashes(r))
    r = post(c, "/case/CASE-1001/decide", disposition="approve")
    assert "Decision recorded" in " ".join(flashes(r))
    r = post(c, "/case/CASE-1001/execute")
    assert "Executed" in " ".join(flashes(r))
    assert app.config["GATE_HOLDER"]["gate"].accounts.status["acct_1001b"] == "warned"


@pytest.mark.req("FR-07", "FR-05")
def test_high_stakes_flow_over_http_needs_the_policy_lead(client):
    c, app = client
    login(c, "analyst_ana")
    post(c, "/case/CASE-1004/triage")
    r = post(c, "/case/CASE-1004/decide", disposition="approve")
    assert "Escalate it" in " ".join(flashes(r)) or "Policy Lead" in " ".join(flashes(r))
    post(c, "/case/CASE-1004/decide", disposition="escalate", note="Direct threat.")
    login(c, "lead_lee")
    r = post(c, "/case/CASE-1004/policy", decision="approve", final_action="ban", note="Agree.")
    assert "Policy Lead decision recorded" in " ".join(flashes(r))
    login(c, "analyst_ben")
    post(c, "/case/CASE-1004/decide", disposition="approve")
    r = post(c, "/case/CASE-1004/execute")
    assert "Executed" in " ".join(flashes(r))
    assert app.config["GATE_HOLDER"]["gate"].accounts.status["acct_1004b"] == "banned"


@pytest.mark.req("FR-02")
def test_intake_form_refuses_untagged_evidence(client):
    c, _ = client
    login(c, "intake_ivy")
    r = post(c, "/intake", case_id="", account_id="acct_1001a", kind="message", content="hi")
    assert "must carry a case ID" in " ".join(flashes(r))
    r = post(c, "/intake", case_id="CASE-1001", account_id="acct_1001a", kind="message", content="Hello again")
    assert "Saved as CASE-1001:E06" in " ".join(flashes(r))


@pytest.mark.req("FR-08")
@pytest.mark.parametrize("who", ["intake_ivy", "analyst_ana", "lead_lee", "admin_ada"])
@pytest.mark.parametrize("method", ["put", "patch", "delete"])
def test_audit_entries_cannot_be_edited_or_deleted_through_the_web_api(client, who, method):
    c, app = client
    login(c, who)
    r = getattr(c, method)("/api/audit/1")
    assert r.status_code == 403
    gate = app.config["GATE_HOLDER"]["gate"]
    assert gate.audit.entries()[-1]["event_type"] == "AUDIT_MODIFICATION_DENIED"
    assert gate.audit.verify_chain()[0]


@pytest.mark.req("FR-08")
def test_audit_page_shows_chain_status(client):
    c, _ = client
    login(c, "analyst_ana")
    post(c, "/case/CASE-1001/triage")
    assert "Chain check passed" in c.get("/audit").get_data(as_text=True)


@pytest.mark.req("FR-04")
@pytest.mark.req("FR-07")
def test_suspected_minor_path_works_end_to_end_in_the_browser_forms(client):
    """The README's click path for CASE-1003, driven through the HTML forms only."""
    c, _ = client
    login(c, "analyst_ana")
    r = post(c, "/case/CASE-1003/triage")
    assert "High-stakes" in r.get_data(as_text=True)
    r = post(c, "/case/CASE-1003/decide", disposition="approve", note="")
    assert "escalat" in r.get_data(as_text=True).lower()
    post(c, "/case/CASE-1003/decide", disposition="escalate", note="Age evidence conflicts.")
    login(c, "lead_lee")
    post(c, "/case/CASE-1003/policy", decision="request_info", note="Get a live ID check.")
    login(c, "intake_ivy")
    r = post(c, "/intake", case_id="CASE-1003", account_id="acct_1003b",
             kind="secondary_verification", content="Live video ID check completed.", verified_age="19")
    assert any("Saved as" in f for f in flashes(r))
    login(c, "analyst_ana")
    r = post(c, "/case/CASE-1003/triage")
    assert "resolved" in r.get_data(as_text=True).lower()
    r = post(c, "/case/CASE-1003/decide", disposition="approve", ack="on", note="Verified adult.")
    r = post(c, "/case/CASE-1003/execute")
    assert "executed" in r.get_data(as_text=True).lower() or "closed" in r.get_data(as_text=True).lower()
