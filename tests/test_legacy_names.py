"""Former ``marga`` names keep working after the rename to ``marg``."""

from __future__ import annotations

import httpx
import pytest

from marg._compat import LEGACY_CONTEXT_HEADER, adopt_legacy_env
from marg.contexts import CONTEXT_HEADER
from marg.vault import VaultClient


def test_legacy_env_is_adopted_when_new_name_unset() -> None:
    """A MARGA_* variable fills in its MARG_* name and warns."""
    env = {"MARGA_AUTH_TOKEN": "old"}
    with pytest.warns(DeprecationWarning):
        assert adopt_legacy_env(env) == ["MARGA_AUTH_TOKEN"]
    assert env["MARG_AUTH_TOKEN"] == "old"


def test_new_env_name_wins_over_legacy() -> None:
    """An explicitly set MARG_* variable is never overwritten."""
    env = {"MARGA_AUTH_TOKEN": "old", "MARG_AUTH_TOKEN": "new"}
    assert adopt_legacy_env(env) == []
    assert env["MARG_AUTH_TOKEN"] == "new"


def test_header_names() -> None:
    """The new header is canonical; the legacy one is still known."""
    assert CONTEXT_HEADER == "x-marg-context"
    assert LEGACY_CONTEXT_HEADER == "x-marga-context"


@pytest.mark.asyncio
async def test_vault_falls_back_to_legacy_context() -> None:
    """A key missing from the ``marg`` context is read from ``marga``."""
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if "/marga/" in request.url.path:
            return httpx.Response(200, json={"context": "marga", "key": "K", "value": "v"})
        return httpx.Response(404, json={"error": "not found"})

    transport = httpx.MockTransport(handler)
    async with VaultClient(
        "https://vault.test", "token", client=httpx.AsyncClient(transport=transport)
    ) as client:
        assert await client.get("K") == "v"
    assert any("/marg/" in p for p in paths) and any("/marga/" in p for p in paths)
