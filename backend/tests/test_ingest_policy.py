"""Unit tests for the ingestion policy: which URLs and local paths sources may reach."""

from __future__ import annotations

import socket
from types import SimpleNamespace

import httpx
import pytest

from app import ingest_policy
from app.ingest_policy import BlockedDestinationError, GuardedTransport, check_local_path, check_url


@pytest.fixture(autouse=True)
def default_policy():
    ingest_policy.configure(SimpleNamespace())
    yield
    ingest_policy.configure(SimpleNamespace())


def _allow(*hosts: str, roots: tuple[str, ...] = ()) -> None:
    ingest_policy.configure(SimpleNamespace(allowed_internal_hosts=list(hosts), local_path_roots=list(roots)))


def _resolve_to(monkeypatch: pytest.MonkeyPatch, ip: str) -> None:
    async def fake_getaddrinfo(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    import asyncio
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "getaddrinfo", fake_getaddrinfo)


# --- URLs ------------------------------------------------------------------------


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/",
    "http://10.1.2.3/wiki",
    "http://192.168.0.10:8080/",
    "http://[::1]/",
    "http://[::ffff:127.0.0.1]/",
    "http://100.64.0.1/",  # CGNAT
    "http://0.0.0.0/",
])
async def test_internal_addresses_are_blocked_by_default(url: str) -> None:
    with pytest.raises(BlockedDestinationError, match="internal address"):
        await check_url(url)


async def test_cloud_metadata_is_blocked_even_when_allow_listed() -> None:
    _allow("169.254.0.0/16")
    with pytest.raises(BlockedDestinationError, match="link-local"):
        await check_url("http://169.254.169.254/latest/meta-data/")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "gopher://x/", "ftp://example.com/"])
async def test_non_http_schemes_are_blocked(url: str) -> None:
    with pytest.raises(BlockedDestinationError, match="http"):
        await check_url(url)


async def test_public_address_is_allowed() -> None:
    await check_url("https://93.184.216.34/page")


async def test_hostname_resolving_to_internal_address_is_blocked(monkeypatch) -> None:
    _resolve_to(monkeypatch, "10.0.0.7")
    with pytest.raises(BlockedDestinationError, match="wiki.corp.example"):
        await check_url("https://wiki.corp.example/space")


@pytest.mark.parametrize("entry", ["wiki.corp.example", "*.corp.example", "10.0.0.0/8"])
async def test_allow_list_admits_intranet_hosts(monkeypatch, entry: str) -> None:
    _allow(entry)
    _resolve_to(monkeypatch, "10.0.0.7")
    await check_url("https://wiki.corp.example/space")


async def test_guarded_transport_blocks_redirect_to_internal_host() -> None:
    def upstream(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://127.0.0.1:6379/"})

    transport = GuardedTransport(httpx.MockTransport(upstream))
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        with pytest.raises(BlockedDestinationError):
            await client.get("https://93.184.216.34/start")


# --- local paths ----------------------------------------------------------------


def test_local_files_are_disabled_without_roots(tmp_path) -> None:
    with pytest.raises(BlockedDestinationError, match="disabled"):
        check_local_path(tmp_path)


def test_local_paths_must_stay_inside_a_root(tmp_path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    (root / "a.md").write_text("hi")
    _allow(roots=(str(root),))

    assert check_local_path(root / "a.md") == (root / "a.md").resolve()
    with pytest.raises(BlockedDestinationError, match="outside"):
        check_local_path(root / ".." / "secrets.env")
