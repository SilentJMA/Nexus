"""Which model providers this installation may use, and where content goes.

Two questions, answered in one place:

- ``problem(provider, base_url)``: is this provider allowed by
  ``compliance.allowed_providers`` / ``compliance.allowed_base_urls``? Returns
  the refusal message, or None. Empty lists allow everything.
- ``provider_locality(provider, base_url)``: does content stay on the
  organisation's network ("local") or leave it ("hosted")?

``configure(compliance)`` loads the lists (idempotent; call on every settings
reload), the same shape as ``app.ingest_policy``.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Iterable
from typing import Any, Literal
from urllib.parse import urlsplit

Locality = Literal["local", "hosted"]

# Where each provider sends requests when no base URL is configured.
DEFAULT_BASE_URLS: dict[str, str] = {
    "anthropic": "https://api.anthropic.com",
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "http://localhost:11434",
    "lmstudio": "http://localhost:1234/v1",
}

# Names that mean "this machine" from inside a container.
_HOST_ALIASES = {"localhost", "host.docker.internal"}

_allowed_providers: frozenset[str] = frozenset()
_allowed_hosts: frozenset[str] = frozenset()
_allowed_suffixes: tuple[str, ...] = ()
_allowed_networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = ()
_restrict_urls = False


class ProviderNotAllowedError(ValueError):
    """The installation's policy forbids this provider or endpoint."""


def configure(compliance: Any) -> None:
    global _allowed_providers, _allowed_hosts, _allowed_suffixes, _allowed_networks, _restrict_urls
    _allowed_providers = frozenset(
        str(p).strip().lower() for p in (getattr(compliance, "allowed_providers", None) or []) if str(p).strip()
    )
    hosts: set[str] = set()
    suffixes: list[str] = []
    networks: list[Any] = []
    entries = [str(e).strip().lower() for e in (getattr(compliance, "allowed_base_urls", None) or [])]
    for entry in filter(None, entries):
        # Accept a bare host, a glob, a CIDR, or a full URL (its host is used).
        if "://" in entry:
            entry = urlsplit(entry).hostname or ""
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            if entry.startswith("*."):
                suffixes.append(entry[1:])
            else:
                hosts.add(entry)
    _allowed_hosts = frozenset(hosts)
    _allowed_suffixes = tuple(suffixes)
    _allowed_networks = tuple(networks)
    _restrict_urls = bool(hosts or suffixes or networks)


def allowed_providers() -> list[str]:
    return sorted(_allowed_providers)


def _host_of(provider: str, base_url: str) -> str:
    url = (base_url or "").strip() or DEFAULT_BASE_URLS.get(provider, "")
    return (urlsplit(url if "://" in url else f"//{url}").hostname or "").lower().rstrip(".")


def _resolve(host: str) -> list[str]:
    return [info[4][0].split("%", 1)[0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]


def _addresses(host: str, resolve: Callable[[str], Iterable[str]]) -> list[Any]:
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        pass
    try:
        return [ipaddress.ip_address(a) for a in resolve(host)]
    except (OSError, ValueError):
        return []


def _is_private(ip: Any) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_private or ip.is_link_local


def provider_locality(
    provider: str, base_url: str = "", *, resolve: Callable[[str], Iterable[str]] = _resolve,
) -> Locality:
    """"local" when requests stay on loopback or private addresses, else "hosted".

    Ollama and LM Studio with no base URL run on this machine. Any provider
    pointed at a host is judged by where that host resolves: local only when
    every address is loopback or private. A host that cannot be resolved is
    treated as hosted — the cautious answer.
    """
    host = _host_of(provider, base_url)
    if not host:
        return "hosted"
    if host in _HOST_ALIASES:
        return "local"
    addresses = _addresses(host, resolve)
    if addresses and all(_is_private(ip) for ip in addresses):
        return "local"
    return "hosted"


def _url_allowed(host: str, resolve: Callable[[str], Iterable[str]]) -> bool:
    if host in _allowed_hosts or any(host.endswith(s) for s in _allowed_suffixes):
        return True
    if _allowed_networks:
        literal: list[Any]
        try:
            literal = [ipaddress.ip_address(host)]
        except ValueError:
            literal = _addresses(host, resolve) if host in _HOST_ALIASES else []
        return bool(literal) and all(any(ip in net for net in _allowed_networks) for ip in literal)
    return False


def problem(
    provider: str, base_url: str = "", *, resolve: Callable[[str], Iterable[str]] = _resolve,
) -> str | None:
    """Why policy forbids this provider/endpoint, or None when it is allowed."""
    provider = (provider or "").strip().lower()
    if not provider:
        return None
    message = f"Provider {provider} is not allowed by this installation's policy"
    if _allowed_providers and provider not in _allowed_providers:
        return f"{message}."
    if _restrict_urls:
        host = _host_of(provider, base_url)
        if not host or not _url_allowed(host, resolve):
            return f"{message}: its endpoint ({host or 'unknown'}) is not in compliance.allowed_base_urls."
    return None


def check(provider: str, base_url: str = "") -> None:
    """Raise ``ProviderNotAllowedError`` unless policy allows the provider."""
    reason = problem(provider, base_url)
    if reason:
        raise ProviderNotAllowedError(reason)
