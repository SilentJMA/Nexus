"""What source ingestion may reach: network destinations and local folders.

Source URLs and paths are chosen by whoever can edit a source, and the backend
fetches them with its own network position and filesystem. Without a policy a
member could point a source at ``http://169.254.169.254/`` (cloud credentials),
an internal admin panel, or ``/app/.env`` and read the result back through search.

Policy (configured from ``settings.ingestion``):

- Only ``http``/``https`` URLs.
- Link-local addresses (169.254.0.0/16, fe80::/10 -- where cloud metadata
  services live) are always refused.
- Other non-public addresses (loopback, RFC 1918, CGNAT, ULA, ...) are refused
  unless the host or its network is listed in ``allowed_internal_hosts`` --
  that's how an intranet Confluence or self-hosted Jira is enabled.
- Local-file ingestion is off unless ``local_path_roots`` names folders; paths
  must then resolve (symlinks included) inside one of them.

LLM provider clients deliberately do not use this: local models on localhost
are configured by admins in Settings, not by source editors.

Known gaps: the destination is resolved here and again by the HTTP client, so
a DNS-rebinding host could still slip through; the headless-browser path
(crawl4ai) only has its start and final URLs checked; and trafilatura fetches
nested sitemaps itself (a blind GET -- only the links it yields are ingested,
and each of those is checked before it is fetched).
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

_ALWAYS_BLOCKED: tuple[IPNetwork, ...] = (
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("fe80::/10"),
)

_allowed_hosts: frozenset[str] = frozenset()
_allowed_host_suffixes: tuple[str, ...] = ()
_allowed_networks: tuple[IPNetwork, ...] = ()
_path_roots: tuple[Path, ...] = ()


class BlockedDestinationError(ValueError):
    """A source tried to reach a URL or path the ingestion policy forbids."""


def configure(ingestion: Any) -> None:
    """Load the allow-lists from an ``IngestionConfig`` (idempotent; call on every settings reload)."""
    global _allowed_hosts, _allowed_host_suffixes, _allowed_networks, _path_roots
    hosts: set[str] = set()
    suffixes: list[str] = []
    networks: list[IPNetwork] = []
    for entry in getattr(ingestion, "allowed_internal_hosts", None) or []:
        entry = str(entry).strip().lower()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            if entry.startswith("*."):
                suffixes.append(entry[1:])  # "*.corp.example" -> ".corp.example"
            else:
                hosts.add(entry)
    _allowed_hosts = frozenset(hosts)
    _allowed_host_suffixes = tuple(suffixes)
    _allowed_networks = tuple(networks)
    _path_roots = tuple(
        Path(p).expanduser().resolve() for p in (getattr(ingestion, "local_path_roots", None) or []) if str(p).strip()
    )


def _host_allowed(host: str) -> bool:
    host = host.lower().rstrip(".")
    return host in _allowed_hosts or any(host.endswith(s) for s in _allowed_host_suffixes)


def _is_internal(ip: IPAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip.is_multicast


def _check_address(host: str, ip: IPAddress) -> None:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if any(ip in net for net in _ALWAYS_BLOCKED):
        raise BlockedDestinationError(f"{host} resolves to link-local address {ip}, which sources may never reach")
    if _is_internal(ip) and not (_host_allowed(host) or any(ip in net for net in _allowed_networks)):
        raise BlockedDestinationError(
            f"{host} resolves to internal address {ip}; an admin can allow it via "
            "ingestion.allowed_internal_hosts in config.yaml"
        )


async def check_url(url: str) -> None:
    """Raise ``BlockedDestinationError`` unless ingestion may fetch ``url``."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BlockedDestinationError(f"Only http(s) URLs can be ingested, not {parts.scheme or 'a bare path'!r}")
    host = parts.hostname
    if not host:
        raise BlockedDestinationError(f"URL has no host: {url!r}")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        _check_address(host, literal)
        return
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise BlockedDestinationError(f"Invalid port in {url!r}") from exc
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return  # unresolvable: the fetch itself will fail with a clearer error
    for info in infos:
        _check_address(host, ipaddress.ip_address(info[4][0].split("%", 1)[0]))


class GuardedTransport(httpx.AsyncBaseTransport):
    """httpx transport that applies :func:`check_url` to every request, redirect hops included."""

    def __init__(self, inner: httpx.AsyncBaseTransport | None = None) -> None:
        self._inner = inner or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await check_url(str(request.url))
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def guarded_client(**kwargs: Any) -> httpx.AsyncClient:
    """An ``httpx.AsyncClient`` for fetching source-supplied URLs."""
    from app.net import RetryingTransport

    return httpx.AsyncClient(transport=GuardedTransport(RetryingTransport()), **kwargs)


def check_local_path(path: str | Path) -> Path:
    """Resolve ``path`` and return it if it lies inside a configured root, else raise."""
    if not _path_roots:
        raise BlockedDestinationError(
            "Local-file ingestion is disabled; an admin can enable it via ingestion.local_path_roots in config.yaml"
        )
    resolved = Path(path).expanduser().resolve()
    if not any(resolved == root or resolved.is_relative_to(root) for root in _path_roots):
        raise BlockedDestinationError(f"{path} is outside ingestion.local_path_roots")
    return resolved


OCR_TERMS_MESSAGE = (
    "ingestion.enable_ocr is on but ingestion.ocr_terms_acknowledged is not. The OCR packages "
    "(surya-ocr, marker-pdf) are GPL-licensed code with model weights under terms that "
    "limit commercial use. Have their licences reviewed (docs/licenses/README.md, "
    "\"Optional OCR packages\"), then set ingestion.ocr_terms_acknowledged: true - or turn "
    "ingestion.enable_ocr off."
)


def check_ocr_terms(settings) -> None:
    """Refuse to start with OCR enabled until its licence terms are acknowledged."""
    ingestion = settings.ingestion
    if ingestion.enable_ocr and not ingestion.ocr_terms_acknowledged:
        raise RuntimeError(OCR_TERMS_MESSAGE)
