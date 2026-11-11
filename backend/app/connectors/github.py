"""GitHub code repository connector."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, AsyncIterator
from uuid import UUID

import httpx

from app.net import RetryingTransport

from app.connectors.base import ListingIncomplete, EmbeddingRow, RawDocument
from app.connectors.chunking import chunk_code, chunk_markdown, chunks_to_rows, is_code_language

logger = logging.getLogger(__name__)

DEFAULT_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".rb",
    ".c", ".cpp", ".h", ".hpp", ".cs", ".swift", ".kt", ".scala",
    ".sql", ".sh", ".bash", ".yaml", ".yml", ".toml", ".json",
    ".md", ".mdx", ".rst", ".txt",
}

SKIP_PATHS = {
    "node_modules/", ".git/", "__pycache__/", ".venv/", "vendor/",
    "dist/", "build/", ".next/", "target/", ".tox/",
}

MAX_FILE_SIZE = 100_000


class GitHubConnector:
    """Connector for GitHub repositories via the REST API."""

    def __init__(self, source_id: UUID) -> None:
        self._source_id = source_id
        self._token: str = ""
        self._repos: list[str] = []
        self._include_extensions: set[str] = DEFAULT_EXTENSIONS
        self._exclude_paths: set[str] = SKIP_PATHS
        self._client: httpx.AsyncClient | None = None

    async def configure(self, config: dict[str, Any]) -> None:
        self._token = config.get("token", "")
        self._repos = config.get("repos", [])
        if exts := config.get("extensions"):
            self._include_extensions = set(exts)
        if skip := config.get("skip_paths"):
            self._exclude_paths = set(skip)

        headers: dict[str, str] = {
            "Accept": "application/vnd.github.v3+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"

        self._client = httpx.AsyncClient(
            base_url="https://api.github.com",
            headers=headers,
            timeout=httpx.Timeout(30.0, connect=10.0),
            transport=RetryingTransport(),
        )

    async def fetch(self, watermark: dict[str, Any] | None) -> AsyncIterator[RawDocument]:
        if not self._client:
            raise RuntimeError("Connector not configured")

        since = watermark.get("since") if watermark else None

        for repo in self._repos:
            async for doc in self._fetch_repo(repo, since):
                yield doc

    def list_refs(self) -> AsyncIterator[str]:
        """Every indexable file on the default branch of each repository."""
        return self._list_refs()

    async def _list_refs(self) -> AsyncIterator[str]:
        if not self._client:
            raise RuntimeError("Connector not configured")
        for repo in self._repos:
            response = await self._client.get(f"/repos/{repo}/git/trees/HEAD", params={"recursive": "1"})
            if response.status_code != 200:
                raise ListingIncomplete(f"GitHub answered {response.status_code} for the tree of {repo}")
            body = response.json()
            if body.get("truncated"):
                # GitHub cuts very large trees short; a partial listing would
                # make every file beyond the cut look deleted.
                raise ListingIncomplete(f"GitHub truncated the tree of {repo}")
            for item in body.get("tree", []):
                path = item.get("path", "")
                if item.get("type") == "blob" and self._should_include(path):
                    yield f"github://{repo}/{path}"

    async def _fetch_repo(
        self, repo: str, since: str | None
    ) -> AsyncIterator[RawDocument]:
        if since:
            async for doc in self._fetch_changed_files(repo, since):
                yield doc
        else:
            async for doc in self._fetch_tree(repo):
                yield doc

    async def _fetch_tree(self, repo: str) -> AsyncIterator[RawDocument]:
        """Fetch all files from the default branch using the Git Trees API."""
        response = await self._client.get(
            f"/repos/{repo}/git/trees/HEAD",
            params={"recursive": "1"},
        )
        if response.status_code != 200:
            logger.error("Failed to fetch tree for %s: %s", repo, response.status_code)
            return

        tree = response.json().get("tree", [])
        for item in tree:
            if item.get("type") != "blob":
                continue
            path = item.get("path", "")
            if not self._should_include(path):
                continue
            if item.get("size", 0) > MAX_FILE_SIZE:
                continue

            content = await self._fetch_file_content(repo, path)
            if content is None:
                continue

            yield RawDocument(
                source_ref=f"github://{repo}/{path}",
                content=content,
                metadata={
                    "repo": repo,
                    "path": path,
                    "language": _detect_language(path),
                    "sha": item.get("sha", ""),
                },
            )

    async def _fetch_changed_files(
        self, repo: str, since: str
    ) -> AsyncIterator[RawDocument]:
        """Fetch files changed since the watermark via the Commits API."""
        page = 1
        seen_paths: set[str] = set()

        while True:
            response = await self._client.get(
                f"/repos/{repo}/commits",
                params={"since": since, "per_page": 100, "page": page},
            )
            if response.status_code != 200:
                break

            commits = response.json()
            if not commits:
                break

            for commit in commits:
                sha = commit.get("sha", "")
                detail = await self._client.get(f"/repos/{repo}/commits/{sha}")
                if detail.status_code != 200:
                    continue

                for file_info in detail.json().get("files", []):
                    path = file_info.get("filename", "")
                    if path in seen_paths:
                        continue
                    if file_info.get("status") == "removed":
                        continue
                    if not self._should_include(path):
                        continue

                    seen_paths.add(path)
                    content = await self._fetch_file_content(repo, path)
                    if content is None:
                        continue

                    yield RawDocument(
                        source_ref=f"github://{repo}/{path}",
                        content=content,
                        metadata={
                            "repo": repo,
                            "path": path,
                            "language": _detect_language(path),
                            "sha": sha,
                        },
                    )

            page += 1

    async def _fetch_file_content(self, repo: str, path: str) -> str | None:
        """Fetch raw file content from GitHub."""
        response = await self._client.get(
            f"/repos/{repo}/contents/{path}",
            headers={"Accept": "application/vnd.github.v3.raw"},
        )
        if response.status_code != 200:
            return None
        try:
            return response.text
        except Exception:
            return None

    def _should_include(self, path: str) -> bool:
        """Check if a file path should be included based on extension and skip rules."""
        for skip in self._exclude_paths:
            if skip in path:
                return False
        ext = ""
        dot_idx = path.rfind(".")
        if dot_idx != -1:
            ext = path[dot_idx:]
        return ext in self._include_extensions

    async def transform(self, doc: RawDocument) -> list[EmbeddingRow]:
        """Split a document into language-aware chunks for embedding."""
        language = doc.metadata.get("language", "unknown")
        path = doc.metadata.get("path", "")

        if is_code_language(language):
            chunks = chunk_code(doc.content, language)
        else:
            chunks = chunk_markdown(doc.content)

        rows: list[EmbeddingRow] = []
        multi = len(chunks) > 1

        if multi and language not in ("markdown", "text", "rst"):
            rows.append(EmbeddingRow(
                source_id=self._source_id,
                source_ref=f"{doc.source_ref}#summary",
                content=f"[File summary: {path}]\n{doc.content[:500]}",
                raw_summary=f"{path} (file summary)",
                metadata={
                    **doc.metadata,
                    "chunk_index": -1,
                    "chunk_type": "file_summary",
                    "total_chunks": len(chunks),
                },
            ))

        rows.extend(chunks_to_rows(doc, chunks, self._source_id,
                                   raw_summary=f"{path} (chunk 1/{len(chunks)})"))
        return rows

    def get_watermark(self) -> dict[str, Any]:
        """Return the current watermark for incremental sync."""
        return {"since": datetime.now(timezone.utc).isoformat()}

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()




def _detect_language(path: str) -> str:
    """Detect programming language from file extension."""
    ext_map = {
        ".py": "python", ".js": "javascript", ".ts": "typescript",
        ".tsx": "typescript", ".jsx": "javascript", ".go": "go",
        ".rs": "rust", ".java": "java", ".rb": "ruby",
        ".c": "c", ".cpp": "cpp", ".h": "c", ".hpp": "cpp",
        ".cs": "csharp", ".swift": "swift", ".kt": "kotlin",
        ".scala": "scala", ".sql": "sql", ".sh": "shell",
        ".bash": "shell", ".yaml": "yaml", ".yml": "yaml",
        ".toml": "toml", ".json": "json", ".md": "markdown",
        ".mdx": "markdown", ".rst": "rst", ".txt": "text",
    }
    dot_idx = path.rfind(".")
    ext = path[dot_idx:] if dot_idx != -1 else ""
    return ext_map.get(ext, "unknown")
