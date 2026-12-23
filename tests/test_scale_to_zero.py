"""Scale-to-zero backends, header credentials, failover scope and vault recovery."""

from __future__ import annotations

import asyncio
from typing import Any, Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from marg import Proxy, transport
from marg import proxy as proxy_module
from marg.availability import AvailabilityResult
from marg.transport import Transport
from marg.vault import VaultClient

Handler = Callable[[httpx.Request], httpx.Response]
CHAT = {"messages": [{"role": "user", "content": "hi"}]}


def _client(handler: Handler) -> httpx.AsyncClient:
    """Build an httpx client answered by ``handler``."""
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _completion(model: str) -> httpx.Response:
    """Build a minimal successful completion."""
    message = {"role": "assistant", "content": "ok"}
    return httpx.Response(
        200, json={"id": "1", "model": model, "choices": [{"index": 0, "message": message}]}
    )


def _proxy(handler: Handler, monkeypatch: pytest.MonkeyPatch, **buddhi: Any) -> Proxy:
    """Build a proxy with a Buddhi-like backend and a paid fallback."""
    monkeypatch.setattr(transport, "COLD_START_INTERVAL", 0.001)
    proxy = Proxy(
        backends={
            "buddhi": {"base_url": "http://buddhi.test/v1", "models": ["qwen"], **buddhi},
            "paid": {"base_url": "http://paid.test/v1", "models": ["claude"]},
        },
        transport=Transport(client=_client(handler)),
    )

    async def reachable(_: Any) -> AvailabilityResult:
        """Report every backend as reachable without probing."""
        return AvailabilityResult(True, 0.0, "")

    monkeypatch.setattr(proxy._availability, "check", reachable)
    return proxy


@pytest.mark.parametrize("stream", [False, True])
def test_cold_start_is_waited_out(monkeypatch: pytest.MonkeyPatch, stream: bool) -> None:
    """503 responses are retried until the backend is up."""
    replies = [503, 503, 200]

    def handler(_: httpx.Request) -> httpx.Response:
        if replies.pop(0) == 503:
            return httpx.Response(503)
        return httpx.Response(200, text="data: [DONE]\n\n") if stream else _completion("qwen")

    client = TestClient(_proxy(handler, monkeypatch, cold_start_timeout=5).build_app())
    response = client.post(
        "/v1/chat/completions", json={**CHAT, "model": "buddhi/qwen", "stream": stream}
    )
    assert response.status_code == 200
    assert replies == []


@pytest.mark.parametrize("model", ["buddhi/qwen", "qwen"])
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(("upstream", "expected"), [(503, 502), (400, 400), (401, 502)])
def test_named_model_never_moves_to_another_model(
    monkeypatch: pytest.MonkeyPatch, model: str, stream: bool, upstream: int, expected: int
) -> None:
    """A named model fails visibly, with the upstream reason, and nobody else is billed."""
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return httpx.Response(upstream, text="upstream reason")

    client = TestClient(_proxy(handler, monkeypatch).build_app())
    response = client.post("/v1/chat/completions", json={**CHAT, "model": model, "stream": stream})
    assert response.status_code == expected
    assert "upstream reason" in response.text
    assert hosts == ["buddhi.test"]


def test_unnamed_model_still_fails_over(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a model preference any backend may answer."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503) if request.url.host == "buddhi.test" else _completion("claude")

    client = TestClient(_proxy(handler, monkeypatch).build_app())
    response = client.post("/v1/chat/completions", json=CHAT)
    assert response.json()["model"] == "claude"


def test_header_secrets_stay_in_their_context() -> None:
    """Header credentials come from each context's vault and are not shared."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"value": request.url.path})

    proxy = Proxy(
        backends={"b": {"base_url": "http://b/v1", "header_secrets": {"Modal-Key": "ID"}}},
        contexts={"one": "vault-one", "two": "vault-two"},
        vault=VaultClient("http://vault", "t", client=_client(handler)),
    )
    one = asyncio.run(proxy.router_for("one")).backends["b"]
    two = asyncio.run(proxy.router_for("two")).backends["b"]
    assert one.headers == {"Modal-Key": "/secrets/vault-one/ID"}
    assert two.headers == {"Modal-Key": "/secrets/vault-two/ID"}


def test_backend_recovers_after_vault_outage(monkeypatch: pytest.MonkeyPatch) -> None:
    """A vault outage at startup does not disable a backend until restart."""
    monkeypatch.setattr(proxy_module, "SECRET_RETRY_INTERVAL", 0.0)
    replies = [httpx.Response(500), httpx.Response(200, json={"value": "key"})]
    vault = VaultClient("http://vault", "t", retries=0, client=_client(lambda _: replies.pop(0)))
    proxy = Proxy(backends={"b": {"base_url": "http://b/v1", "api_key_secret": "K"}}, vault=vault)
    with pytest.raises(proxy_module.NoBackendsForContextError):
        asyncio.run(proxy.router_for("default"))
    assert asyncio.run(proxy.router_for("default")).backends["b"].api_key == "key"
