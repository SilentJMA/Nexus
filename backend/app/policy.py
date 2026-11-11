"""Transparency texts and the acceptable-use policy version.

One place decides what the user is told and what they are asked to accept:

- the AI notice shown under the question box (configured text, or the UI's
  translated default when unset),
- the privacy-notice link,
- the acceptable-use text, inline in ``config.yaml`` or a file next to it,
- the policy version: a fingerprint of the acceptable-use text and the notice
  link, so editing either asks everyone to accept again.

Interface: ``current_policy(settings) -> Policy``.
"""

from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_FILE_SUFFIXES = (".md", ".txt")


@dataclass(frozen=True)
class Policy:
    ai_notice: str            # "" = the UI shows its translated default
    privacy_notice_url: str
    acceptable_use: str       # markdown; "" = none configured
    version: str              # 16 hex characters
    required: bool            # users must accept before asking


def policy_version(acceptable_use: str, privacy_notice_url: str) -> str:
    material = f"{acceptable_use.strip()}\n{privacy_notice_url.strip()}"
    return hashlib.sha256(material.encode()).hexdigest()[:16]


def _config_dir() -> Path:
    return Path(os.environ.get("DK_CONFIG_PATH", "../config.yaml")).resolve().parent


def resolve_acceptable_use(value: str, config_dir: Path | None = None) -> str:
    """The acceptable-use text: ``value`` itself, or the file it names.

    A single-line value ending in .md or .txt is read as a path relative to the
    directory holding ``config.yaml``. Paths that leave that directory are
    refused, so a setting cannot be used to read arbitrary files.
    """
    value = (value or "").strip()
    if not value or "\n" in value or not value.lower().endswith(_FILE_SUFFIXES):
        return value
    base = (config_dir or _config_dir()).resolve()
    path = (base / value).resolve()
    if base != path.parent and base not in path.parents:
        logger.warning("app.acceptable_use points outside the config directory; ignored")
        return ""
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        logger.warning("app.acceptable_use names a file that cannot be read: %s", path.name)
        return ""


def current_policy(settings: Any) -> Policy:
    app = settings.app
    text = resolve_acceptable_use(app.acceptable_use)
    url = (app.privacy_notice_url or "").strip()
    return Policy(
        ai_notice=(app.ai_notice or "").strip(),
        privacy_notice_url=url,
        acceptable_use=text,
        version=policy_version(text, url),
        required=bool(settings.compliance.require_policy_acceptance),
    )
