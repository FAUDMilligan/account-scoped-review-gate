"""Optional provider for a SELF-HOSTED model (for example an Ollama server).

Why only loopback: NFR-02 says sensitive data must not leave the company's
controlled environment or reach a vendor that retains or trains on it. This
provider therefore refuses any host except loopback unless the operator
explicitly allows another host that they control.

The model's reply is untrusted input. It is parsed strictly; anything that is
not the expected JSON shape raises ``ProviderError`` and the case is routed to
a human with a "draft unavailable" flag. Citations and quotes are NOT trusted
here - the checker verifies them afterwards like any other provider's output.

This module is exercised in tests against a local fake server, not a real model.
"""
from __future__ import annotations

import json
import urllib.request
from urllib.parse import urlparse

from .context import ScopedContext
from .errors import ProviderError
from .models import Action, Claim
from .provider import RawDraft

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}

SYSTEM_PROMPT = (
    "You assist a Trust & Safety analyst. Use ONLY the evidence items provided. "
    "Reply with a single JSON object: "
    '{"claims":[{"text":str,"citations":[evidence_id,...],"quote":str|null}],'
    '"recommended_action":"no_action|warn|suspend_7d|ban|refer_law_enforcement",'
    '"confidence":number between 0 and 1,"rationale":str}. '
    "Every claim must cite at least one evidence_id. If the evidence is missing, "
    "incomplete or contradictory, say so instead of guessing."
)


class LocalLLMProvider:
    name = "local-llm"

    def __init__(self, base_url: str = "http://127.0.0.1:11434", model: str = "llama3",
                 timeout: float = 30.0, allow_hosts=()):
        host = urlparse(base_url).hostname or ""
        if host not in LOOPBACK_HOSTS and host not in set(allow_hosts):
            raise ProviderError(
                f"Refusing to send case data to '{host}'. Only loopback hosts are "
                "allowed unless the operator lists the host explicitly."
            )
        self._url = base_url.rstrip("/") + "/api/chat"
        self._model = model
        self._timeout = timeout

    def build_messages(self, ctx: ScopedContext) -> list:
        lines = []
        for e in ctx.evidence:
            lines.append(f"[{e.evidence_id}] account={e.account_id} kind={e.kind} "
                         f"facts={json.dumps(e.facts, sort_keys=True)}\n{e.content}")
        user = (f"Case category: {ctx.category}\nReported account: {ctx.reported_account}\n"
                f"Reporter account: {ctx.reporter_account}\n\nEVIDENCE:\n" + "\n\n".join(lines))
        return [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user}]

    def draft(self, ctx: ScopedContext) -> RawDraft:
        body = json.dumps({
            "model": self._model, "messages": self.build_messages(ctx),
            "stream": False, "format": "json",
        }).encode("utf-8")
        req = urllib.request.Request(self._url, data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # network, timeout, bad JSON envelope
            raise ProviderError(f"Model call failed: {exc}") from exc
        return self.parse_reply(payload.get("message", {}).get("content", ""))

    @staticmethod
    def parse_reply(text: str) -> RawDraft:
        try:
            data = json.loads(text)
            claims = []
            for c in data["claims"]:
                claims.append(Claim(
                    text=str(c["text"]),
                    citations=tuple(str(x) for x in c.get("citations", [])),
                    quote=(str(c["quote"]) if c.get("quote") else None),
                ))
            conf = float(data["confidence"])
            if not 0.0 <= conf <= 1.0:
                raise ValueError("confidence out of range")
            return RawDraft(
                claims=claims,
                recommended_action=Action(data["recommended_action"]),
                confidence=conf,
                rationale=str(data.get("rationale", "")),
            )
        except Exception as exc:
            raise ProviderError(f"Model reply was not usable: {exc}") from exc
