"""The optional self-hosted model adapter, tested against a local fake server (no real model)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tsgate import ReviewGate
from tsgate.errors import ProviderError
from tsgate.llm_provider import LocalLLMProvider
from tests import seeds
from tests.conftest import ANA


class _Handler(BaseHTTPRequestHandler):
    reply = ""
    seen = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        type(self).seen.append(json.loads(body))
        out = json.dumps({"message": {"content": type(self).reply}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    _Handler.seen = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _gate(url):
    g = ReviewGate(provider=LocalLLMProvider(base_url=url))
    seeds.harassment(g, 9700)
    seeds.harassment(g, 9701)
    return g


@pytest.mark.req("NFR-02")
@pytest.mark.parametrize("url", ["https://api.example.com", "http://10.0.0.5:11434", "http://localhost.evil.test"])
def test_non_loopback_hosts_are_refused(url):
    with pytest.raises(ProviderError):
        LocalLLMProvider(base_url=url)


@pytest.mark.req("NFR-02")
def test_operator_can_allow_a_named_internal_host():
    assert LocalLLMProvider(base_url="http://models.internal:11434", allow_hosts={"models.internal"})


@pytest.mark.req("FR-01", "NFR-02")
def test_only_the_active_cases_evidence_is_sent_to_the_model(server):
    srv, url = server
    _Handler.reply = json.dumps({"claims": [{"text": "Contact continued.", "citations": ["CASE-9700:E02"]}],
                                 "recommended_action": "warn", "confidence": 0.9, "rationale": "r"})
    g = _gate(url)
    case = g.engine.request_triage(ANA, "CASE-9700")
    sent = json.dumps(_Handler.seen[0])
    assert "CASE-9700:E01" in sent and "CASE-9701" not in sent and "user_9701" not in sent
    assert case.draft.provider_name == "local-llm" and not case.flags


@pytest.mark.req("FR-03")
def test_model_output_is_untrusted_citations_are_still_checked(server):
    srv, url = server
    _Handler.reply = json.dumps({"claims": [{"text": "They threatened someone.", "citations": []},
                                            {"text": "They quoted a lie.", "citations": ["CASE-9700:E01"],
                                             "quote": "never said this"}],
                                 "recommended_action": "ban", "confidence": 0.95, "rationale": "r"})
    case = _gate(url).engine.request_triage(ANA, "CASE-9700")
    assert {"uncited_claim", "unsupported_quote", "irreversible_on_weak_evidence"} <= {f.code.value for f in case.flags}


@pytest.mark.req("FR-05")
@pytest.mark.parametrize("reply", [
    "not json at all",
    "{}",
    json.dumps({"claims": [], "recommended_action": "launch_missiles", "confidence": 0.5}),
    json.dumps({"claims": [], "recommended_action": "warn", "confidence": 1.7}),
])
def test_malformed_model_replies_route_to_a_human_with_a_provider_failure_flag(server, reply):
    srv, url = server
    _Handler.reply = reply
    case = _gate(url).engine.request_triage(ANA, "CASE-9700")
    assert case.state.value == "pending_review"
    assert [f.code.value for f in case.flags] == ["provider_failure"]


@pytest.mark.req("FR-05")
def test_unreachable_model_server_routes_to_a_human():
    g = _gate("http://127.0.0.1:9")  # nothing listens here
    case = g.engine.request_triage(ANA, "CASE-9700")
    assert case.draft.status == "unavailable" and case.state.value == "pending_review"
