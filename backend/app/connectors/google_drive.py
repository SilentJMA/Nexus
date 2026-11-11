"""Google Drive connector.

Fetches Google Docs / Sheets / Slides and other files from a set of Drive
folders (recursively), exports them to text/CSV, and yields ``RawDocument``s
for the sync pipeline. Uses the Drive v3 REST API directly (no `google-api-*`
dependency) — service-account JWT for authentication.

Configuration:
    {
        "provider": "google_drive",       # dispatcher key on source_type=custom
        "service_account_json": {...},     # the raw service-account key JSON
        "folder_ids": ["<drive-folder-id>", ...],
        "max_file_size": 5_000_000,        # optional, default 5MB
        "tags": {"team": "eng"}            # optional
    }

Service accounts must have the folders shared with them (Editor / Viewer);
sharing the folder is what grants read access — no OAuth flow needed.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, AsyncIterator
from uuid import UUID

import httpx

from app.net import RetryingTransport
from jose import jwt

from app.connectors.base import EmbeddingRow, RawDocument
from app.connectors.chunking import chunk_markdown, chunks_to_rows

logger = logging.getLogger(__name__)

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_DRIVE_API = "https://www.googleapis.com/drive/v3"
_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
_TOKEN_LEEWAY = 60  # refresh a bit early

# Which mimeType each Google-native format is exported as.
_EXPORT_MIME = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
}
_GOOGLE_MIMES = frozenset(_EXPORT_MIME) | {"application/vnd.google-apps.folder"}

# Plain-text mime prefixes we ingest as-is (download instead of export).
_TEXT_MIMES = ("text/", "application/json", "application/xml")


class GoogleDriveConnector:
    """Traverses Google Drive folders and yields documents for indexing."""

    def __init__(self, source_id: UUID) -> None:
        self._source_id = source_id
        self._client: httpx.AsyncClient | None = None
        self._sa_info: dict[str, Any] = {}
        self._folder_ids: list[str] = []
        self._max_file_size: int = 5_000_000
        self._tags: dict[str, Any] = {}
        self._access_token: str | None = None
        self._access_token_expiry: float = 0.0
        self._latest_modified: str = ""

    async def configure(self, config: dict[str, Any]) -> None:
        sa = config.get("service_account_json") or {}
        if not sa.get("client_email") or not sa.get("private_key"):
            raise ValueError(
                "google_drive connector requires service_account_json with "
                "client_email and private_key fields"
            )
        self._sa_info = sa
        self._folder_ids = [str(f) for f in config.get("folder_ids", []) if f]
        if not self._folder_ids:
            raise ValueError("google_drive connector requires at least one folder_id")
        self._max_file_size = int(config.get("max_file_size", 5_000_000))
        self._tags = dict(config.get("tags") or {})
        self._client = httpx.AsyncClient(timeout=30.0, transport=RetryingTransport())

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        since: datetime | None = None
        if watermark and watermark.get("modified_time"):
            try:
                since = datetime.fromisoformat(watermark["modified_time"].replace("Z", "+00:00"))
            except ValueError:
                since = None

        for folder_id in self._folder_ids:
            async for file in self._walk_folder(folder_id):
                mime = file.get("mimeType", "")
                if mime == "application/vnd.google-apps.folder":
                    continue

                modified_time = _parse_rfc3339(file.get("modifiedTime"))
                if since and modified_time and modified_time <= since:
                    continue
                if modified_time and file.get("modifiedTime", "") > self._latest_modified:
                    self._latest_modified = file["modifiedTime"]

                if int(file.get("size", 0) or 0) > self._max_file_size and mime not in _GOOGLE_MIMES:
                    logger.debug("Skipping %s: exceeds max_file_size", file.get("name"))
                    continue

                content = await self._download_content(file)
                if not content or not content.strip():
                    continue

                yield RawDocument(
                    source_ref=f"gdrive://{file['id']}",
                    content=content,
                    metadata={
                        "type": "google_drive",
                        "name": file.get("name", ""),
                        "mime_type": mime,
                        "web_view_link": file.get("webViewLink", ""),
                        "folder_id": folder_id,
                        **self._tags,
                    },
                    created_at=_parse_rfc3339(file.get("createdTime")),
                    updated_at=modified_time,
                )

    def list_refs(self) -> AsyncIterator[str]:
        """Every file currently under the configured folders (not in the bin)."""
        return self._list_refs()

    async def _list_refs(self) -> AsyncIterator[str]:
        for folder_id in self._folder_ids:
            async for file in self._walk_folder(folder_id):
                if file.get("id"):
                    yield f"gdrive://{file['id']}"

    async def transform(self, doc: RawDocument) -> list[EmbeddingRow]:
        chunks = chunk_markdown(doc.content)
        return chunks_to_rows(doc, chunks, self._source_id)

    def get_watermark(self) -> dict[str, Any]:
        return {"modified_time": self._latest_modified or ""}

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # ------------------------------------------------------------------
    # Internal — folder traversal
    # ------------------------------------------------------------------

    async def _walk_folder(self, folder_id: str) -> AsyncIterator[dict[str, Any]]:
        """BFS across a folder and its nested subfolders."""
        pending: list[str] = [folder_id]
        seen: set[str] = set()

        while pending:
            current = pending.pop(0)
            if current in seen:
                continue
            seen.add(current)

            page_token: str | None = None
            while True:
                params = {
                    "q": f"'{current}' in parents and trashed=false",
                    "fields": "nextPageToken,files(id,name,mimeType,size,modifiedTime,createdTime,webViewLink)",
                    "pageSize": 100,
                    "supportsAllDrives": "true",
                    "includeItemsFromAllDrives": "true",
                }
                if page_token:
                    params["pageToken"] = page_token

                data = await self._api_get("/files", params=params)
                for f in data.get("files", []):
                    if f.get("mimeType") == "application/vnd.google-apps.folder":
                        pending.append(f["id"])
                    else:
                        yield f
                page_token = data.get("nextPageToken")
                if not page_token:
                    break

    # ------------------------------------------------------------------
    # Internal — download & export
    # ------------------------------------------------------------------

    async def _download_content(self, file: dict[str, Any]) -> str:
        mime = file.get("mimeType", "")
        file_id = file["id"]

        if mime in _EXPORT_MIME:
            export_mime = _EXPORT_MIME[mime]
            resp = await self._api_get_raw(
                f"/files/{file_id}/export",
                params={"mimeType": export_mime},
            )
            return resp.text

        if any(mime.startswith(prefix) for prefix in _TEXT_MIMES):
            resp = await self._api_get_raw(
                f"/files/{file_id}",
                params={"alt": "media", "supportsAllDrives": "true"},
            )
            return resp.text

        # Non-text binary (PDFs, images, Office files) — skipped until #75 lands.
        logger.debug("Skipping non-text mime %s for %s", mime, file.get("name"))
        return ""

    # ------------------------------------------------------------------
    # Internal — auth + HTTP
    # ------------------------------------------------------------------

    async def _api_get(self, path: str, *, params: dict[str, Any]) -> dict[str, Any]:
        resp = await self._api_get_raw(path, params=params)
        return resp.json()

    async def _api_get_raw(self, path: str, *, params: dict[str, Any]) -> httpx.Response:
        assert self._client is not None
        token = await self._ensure_token()
        resp = await self._client.get(
            f"{_DRIVE_API}{path}",
            headers={"Authorization": f"Bearer {token}"},
            params=params,
        )
        if resp.status_code == 401:
            # Token expired between check and call — force refresh and retry once.
            self._access_token = None
            token = await self._ensure_token()
            resp = await self._client.get(
                f"{_DRIVE_API}{path}",
                headers={"Authorization": f"Bearer {token}"},
                params=params,
            )
        resp.raise_for_status()
        return resp

    async def _ensure_token(self) -> str:
        now = time.time()
        if self._access_token and now < self._access_token_expiry - _TOKEN_LEEWAY:
            return self._access_token

        assertion = _build_assertion(self._sa_info)
        assert self._client is not None
        resp = await self._client.post(
            _TOKEN_URL,
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            },
        )
        resp.raise_for_status()
        payload = resp.json()
        self._access_token = payload["access_token"]
        self._access_token_expiry = now + int(payload.get("expires_in", 3600))
        return self._access_token


def _build_assertion(sa: dict[str, Any]) -> str:
    """Build a signed JWT that the token endpoint exchanges for an access token."""
    now = int(time.time())
    claims = {
        "iss": sa["client_email"],
        "scope": _SCOPE,
        "aud": _TOKEN_URL,
        "iat": now,
        "exp": now + 3600,
    }
    return jwt.encode(claims, sa["private_key"], algorithm="RS256")


def _parse_rfc3339(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
