"""Unit tests for the MCP server tools (no database, no network, no ripgrep binary)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

pytest.importorskip("mcp.server.fastmcp", reason="optional dependency: pip install -r requirements-optional.txt")

import app.mcp.server as mcp_server  # noqa: E402
from app.search.pipeline import EvidenceRow, SearchResult  # noqa: E402


class _FakePipeline:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def search(self, *args: Any, **kwargs: Any) -> SearchResult:
        rows = [
            EvidenceRow(content=f"doc {i}", source_url=f"https://x/{i}", source_type="wiki",
                        source_name="Wiki", score=1.0 - i / 10, recency=1.0)
            for i in range(5)
        ]
        return SearchResult(evidence=rows, active_tools=["vector"], fused_count=5, rerank_ran=False)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(mcp_server, "SearchPipeline", _FakePipeline)
    monkeypatch.setattr(mcp_server, "ProviderRegistry", lambda *a, **k: object())
    return mcp_server._create_mcp_server()


def _payload(result: Any) -> list[dict]:
    # FastMCP 1.x returns either a content list or (content, structured) tuple.
    content = result[0] if isinstance(result, tuple) else result
    return json.loads(content[0].text)


@pytest.mark.parametrize("tool", ["search", "search_slack", "search_code", "search_wiki"])
async def test_search_tools_return_top_k_evidence(server, tool: str) -> None:
    rows = _payload(await server.call_tool(tool, {"query": "deploy", "top_k": 2}))
    assert [r["source_url"] for r in rows] == ["https://x/0", "https://x/1"]


async def test_ripgrep_pattern_cannot_inject_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[str] = []

    class _Proc:
        async def communicate(self) -> tuple[bytes, bytes]:
            return b"", b""

    async def fake_exec(*argv: str, **kwargs: Any) -> _Proc:
        captured.extend(argv)
        return _Proc()

    monkeypatch.setattr("shutil.which", lambda _: "rg")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    await mcp_server._ripgrep_search("--pre=calc.exe", "-x", 5)

    # The hostile pattern is an -e value and every positional follows "--".
    assert captured[captured.index("-e") + 1] == "--pre=calc.exe"
    assert captured.index("--") > captured.index("-e")
    assert "--pre=calc.exe" not in captured[: captured.index("-e")]
    assert "--glob=-x" in captured
