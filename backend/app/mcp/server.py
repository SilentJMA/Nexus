"""MCP server exposing Nexus retrieval tools over stdio transport."""

# No `from __future__ import annotations`: FastMCP (<1.13) inspects tool
# parameter annotations with issubclass(), which fails on string annotations.

import asyncio
import hashlib
import json
import logging
import os
import subprocess
from typing import Any

from mcp.server.fastmcp import FastMCP
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import load_settings
from app.providers.registry import ProviderRegistry
from app.search.pipeline import SearchFilters, SearchPipeline

logger = logging.getLogger(__name__)


def _build_mcp_filters(
    source_types: list[str] | None = None,
    date_after: str | None = None,
    date_before: str | None = None,
    metadata: dict | None = None,
) -> SearchFilters | None:
    """Convert MCP tool kwargs into a SearchFilters instance (or None)."""
    if not any([source_types, date_after, date_before, metadata]):
        return None
    from datetime import datetime
    return SearchFilters(
        source_types=source_types,
        date_after=datetime.fromisoformat(date_after) if date_after else None,
        date_before=datetime.fromisoformat(date_before) if date_before else None,
        metadata_filters=metadata,
    )

TOP_K = 20


from app.access import AccessConfigurationError as McpConfigurationError  # noqa: E402


async def _scoped_each(project_ids: list[str] | None, run, top_k: int) -> str:
    """Run a single-project query over each readable project and merge."""
    merged: list[Any] = []
    for pid in project_ids or []:
        merged.extend(json.loads(await run(pid)))
    return json.dumps(merged[:top_k], indent=2)


def _create_mcp_server() -> FastMCP:
    """Build and return a configured FastMCP server with all retrieval tools."""
    mcp = FastMCP(
        name="nexus",
        instructions="Nexus knowledge base retrieval tools. Use these to search across code, Slack, wikis, and documents.",
    )

    settings = load_settings()
    scoped = bool(settings.access.scope_by_project)
    api_key = os.environ.get("NEXUS_MCP_API_KEY", "").strip()
    if scoped and not api_key:
        raise McpConfigurationError(
            "access.scope_by_project is on, so the MCP server acts as one user and needs that "
            "user's API key. Set NEXUS_MCP_API_KEY (create a key under Profile -> API Keys)."
        )
    engine = create_async_engine(
        settings.database.url,
        pool_size=5,
        max_overflow=5,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    registry = ProviderRegistry(settings.providers)

    async def _projects(db: AsyncSession, project_id: str | None) -> tuple[list[str] | None, bool]:
        """The projects a tool call searches, and whether that list is exact.

        Unscoped installs keep the old meaning: no project means everything.
        Scoped installs resolve the key to its user on every call (a revoked
        key stops working at once) and narrow to what that user can read.
        """
        if not scoped:
            return ([project_id] if project_id else None), False
        from app.access import scope_for_api_key
        scope = await scope_for_api_key(db, api_key, settings)
        resolved = await scope.query_projects(db, [project_id] if project_id else [])
        return resolved.project_ids, True

    # ------------------------------------------------------------------
    # Tool: search
    # ------------------------------------------------------------------

    @mcp.tool(
        name="search",
        description="Semantic and full-text search across all knowledge sources. Returns ranked evidence rows with content, source URL, type, and relevance score. Optional filters: source_types (list), date_after (ISO 8601), date_before (ISO 8601), metadata (JSON object for JSONB containment).",
    )
    async def search(
        query: str,
        project_id: str | None = None,
        top_k: int = 10,
        source_types: list[str] | None = None,
        date_after: str | None = None,
        date_before: str | None = None,
        metadata: dict | None = None,
    ) -> str:
        from app.search.pipeline import SearchFilters
        filters = _build_mcp_filters(source_types, date_after, date_before, metadata)
        async with session_factory() as db:
            pipeline = SearchPipeline(db, registry, settings.search)
            pids, exact = await _projects(db, project_id)
            results = await pipeline.search(query, pids, tools=["vector", "fulltext"], filters=filters, restricted=exact)
            return _format_results(results.evidence[:top_k])

    # ------------------------------------------------------------------
    # Tool: search_slack
    # ------------------------------------------------------------------

    @mcp.tool(
        name="search_slack",
        description="Search Slack messages and thread summaries. Returns matching messages with channel, timestamp, and distilled thread summaries when available.",
    )
    async def search_slack(query: str, project_id: str | None = None, top_k: int = 10) -> str:
        async with session_factory() as db:
            pipeline = SearchPipeline(db, registry, settings.search)
            pids, exact = await _projects(db, project_id)
            results = await pipeline.search(query, pids, tools=["slack_fts", "thread_summary"], restricted=exact)
            return _format_results(results.evidence[:top_k])

    # ------------------------------------------------------------------
    # Tool: search_code
    # ------------------------------------------------------------------

    @mcp.tool(
        name="search_code",
        description="Semantic search over indexed code repositories. Returns matching code snippets with file paths, language, and relevance score.",
    )
    async def search_code(query: str, project_id: str | None = None, top_k: int = 10) -> str:
        async with session_factory() as db:
            pipeline = SearchPipeline(db, registry, settings.search)
            pids, exact = await _projects(db, project_id)
            results = await pipeline.search(query, pids, tools=["code"], restricted=exact)
            return _format_results(results.evidence[:top_k])

    # ------------------------------------------------------------------
    # Tool: search_wiki
    # ------------------------------------------------------------------

    @mcp.tool(
        name="search_wiki",
        description="Semantic search over wiki and documentation sources. Returns matching documentation passages with source URLs.",
    )
    async def search_wiki(query: str, project_id: str | None = None, top_k: int = 10) -> str:
        async with session_factory() as db:
            pipeline = SearchPipeline(db, registry, settings.search)
            pids, exact = await _projects(db, project_id)
            results = await pipeline.search(query, pids, tools=["wiki_vector"], restricted=exact)
            return _format_results(results.evidence[:top_k])

    # ------------------------------------------------------------------
    # Tool: who_knows
    # ------------------------------------------------------------------

    @mcp.tool(
        name="who_knows",
        description="Find people with demonstrated expertise on a topic. Queries Slack threads to find users who provided answers on the given topic, ranked by frequency and recency.",
    )
    async def who_knows(topic: str, project_id: str | None = None, top_k: int = 5) -> str:
        async with session_factory() as db:
            pids, exact = await _projects(db, project_id)
            if exact:
                return await _scoped_each(pids, lambda pid: _who_knows_query(db, registry, topic, pid, top_k), top_k)
            return await _who_knows_query(db, registry, topic, project_id, top_k)

    # ------------------------------------------------------------------
    # Tool: recent_prs
    # ------------------------------------------------------------------

    @mcp.tool(
        name="recent_prs",
        description="Find recent pull requests relevant to a topic. Searches PR titles and descriptions in indexed code repositories.",
    )
    async def recent_prs(topic: str, project_id: str | None = None, top_k: int = 10) -> str:
        async with session_factory() as db:
            pids, exact = await _projects(db, project_id)
            if exact:
                return await _scoped_each(pids, lambda pid: _recent_prs_query(db, registry, topic, pid, top_k), top_k)
            return await _recent_prs_query(db, registry, topic, project_id, top_k)

    # ------------------------------------------------------------------
    # Tool: ripgrep_code
    # ------------------------------------------------------------------

    @mcp.tool(
        name="ripgrep_code",
        description="Lexical code search using ripgrep for exact string matches. Searches cloned repositories for error messages, function names, config keys, or any literal pattern.",
    )
    async def ripgrep_code(pattern: str, file_glob: str | None = None, max_results: int = 20) -> str:
        if scoped:
            # Cloned repositories on disk are not tied to projects, so this
            # tool cannot honour a user's scope. Use search_code instead.
            return json.dumps({"error": "ripgrep_code is unavailable when access.scope_by_project is on; use search_code."})
        return await _ripgrep_search(pattern, file_glob, max_results)

    return mcp


# ------------------------------------------------------------------
# Helper: format evidence rows as JSON
# ------------------------------------------------------------------

def _format_results(rows: list) -> str:
    results = []
    for row in rows:
        results.append({
            "content": row.content[:2000],
            "source_url": row.source_url,
            "source_type": row.source_type,
            "source_name": row.source_name,
            "score": round(row.score, 4),
        })
    return json.dumps(results, indent=2)


# ------------------------------------------------------------------
# Who-knows query implementation
# ------------------------------------------------------------------

async def _who_knows_query(
    db: AsyncSession,
    registry: ProviderRegistry,
    topic: str,
    project_id: str | None,
    top_k: int,
) -> str:
    query_embedding = await _embed(registry, topic)
    embedding_literal = "[" + ",".join(str(v) for v in query_embedding) + "]"

    params: dict[str, Any] = {
        "embedding": embedding_literal,
        "top_k": top_k,
        "match_limit": 50,
    }

    project_filter = ""
    if project_id:
        project_filter = "JOIN project_sources ps ON ps.source_id = se.source_id WHERE ps.project_id = CAST(:project_id AS uuid) AND"
        params["project_id"] = project_id
    else:
        project_filter = "WHERE"

    result = await db.execute(
        text(f"""
            WITH relevant_threads AS (
                SELECT
                    se.content,
                    se.metadata,
                    se.created_at,
                    1 - (se.embedding <=> CAST(:embedding AS vector)) AS similarity
                FROM slack_embeddings se
                {project_filter}
                    se.raw_summary != ''
                ORDER BY se.embedding <=> CAST(:embedding AS vector)
                LIMIT :match_limit
            )
            SELECT
                metadata->>'user' AS user_id,
                metadata->>'user_name' AS user_name,
                COUNT(*) AS thread_count,
                MAX(created_at) AS last_active,
                AVG(similarity) AS avg_relevance
            FROM relevant_threads
            WHERE metadata->>'user' IS NOT NULL
            GROUP BY metadata->>'user', metadata->>'user_name'
            ORDER BY COUNT(*) * AVG(similarity) DESC
            LIMIT :top_k
        """),
        params,
    )

    rows = result.fetchall()
    experts = []
    for row in rows:
        experts.append({
            "user_id": row.user_id,
            "user_name": row.user_name or row.user_id,
            "thread_count": row.thread_count,
            "last_active": row.last_active.isoformat() if row.last_active else None,
            "avg_relevance": round(float(row.avg_relevance), 4),
        })

    return json.dumps(experts, indent=2)


# ------------------------------------------------------------------
# Recent PRs query implementation
# ------------------------------------------------------------------

async def _recent_prs_query(
    db: AsyncSession,
    registry: ProviderRegistry,
    topic: str,
    project_id: str | None,
    top_k: int,
) -> str:
    query_embedding = await _embed(registry, topic)
    embedding_literal = "[" + ",".join(str(v) for v in query_embedding) + "]"

    params: dict[str, Any] = {
        "embedding": embedding_literal,
        "top_k": top_k,
    }

    project_filter = ""
    if project_id:
        project_filter = "JOIN project_sources ps ON ps.source_id = ce.source_id WHERE ps.project_id = CAST(:project_id AS uuid) AND"
        params["project_id"] = project_id
    else:
        project_filter = "WHERE"

    result = await db.execute(
        text(f"""
            SELECT
                ce.content,
                ce.source_ref,
                ce.metadata,
                ds.name AS source_name,
                ce.created_at,
                1 - (ce.embedding <=> CAST(:embedding AS vector)) AS similarity
            FROM code_embeddings ce
            JOIN data_sources ds ON ds.id = ce.source_id
            {project_filter}
                ce.metadata->>'chunk_type' = 'file_summary'
            ORDER BY ce.embedding <=> CAST(:embedding AS vector)
            LIMIT :top_k
        """),
        params,
    )

    rows = result.fetchall()
    prs = []
    for row in rows:
        meta = row.metadata or {}
        prs.append({
            "source_name": row.source_name,
            "file_path": meta.get("file_path", row.source_ref),
            "summary": row.content[:500],
            "similarity": round(float(row.similarity), 4),
            "last_updated": row.created_at.isoformat() if row.created_at else None,
        })

    return json.dumps(prs, indent=2)


# ------------------------------------------------------------------
# Ripgrep search implementation
# ------------------------------------------------------------------

async def _ripgrep_search(
    pattern: str,
    file_glob: str | None,
    max_results: int,
) -> str:
    import shutil

    rg_path = shutil.which("rg")
    if not rg_path:
        return json.dumps({"error": "ripgrep (rg) is not installed on this system"})

    repos_dir = "repos"

    cmd = [
        rg_path,
        "--json",
        "--max-count", str(max_results),
        "--max-columns", "200",
    ]
    if file_glob:
        cmd.append(f"--glob={file_glob}")
    # The pattern is model-supplied (and so steerable by indexed content): pass
    # it via -e and end option parsing, so "--pre=<cmd>" is searched for rather
    # than parsed as a flag that makes rg execute a program per file.
    cmd.extend(["-e", pattern, "--", repos_dir])

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30)
    except FileNotFoundError:
        return json.dumps({"error": f"repos directory '{repos_dir}' not found"})
    except asyncio.TimeoutError:
        return json.dumps({"error": "ripgrep search timed out after 30 seconds"})

    matches = []
    for line in stdout.decode(errors="replace").splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue

        if entry.get("type") == "match":
            data = entry.get("data", {})
            path_data = data.get("path", {})
            file_path = path_data.get("text", "")
            line_number = data.get("line_number", 0)
            lines_data = data.get("lines", {})
            line_text = lines_data.get("text", "").strip()

            matches.append({
                "file": file_path,
                "line": line_number,
                "text": line_text[:300],
            })

        if len(matches) >= max_results:
            break

    return json.dumps(matches, indent=2)


# ------------------------------------------------------------------
# Shared helpers
# ------------------------------------------------------------------

async def _embed(registry: ProviderRegistry, text_: str) -> list[float]:
    provider = registry.get_embed_provider()
    embeddings = await provider.embed([text_])
    return embeddings[0]


# ------------------------------------------------------------------
# Entry point
# ------------------------------------------------------------------

def main() -> None:
    """Run the MCP server over stdio."""
    import asyncio

    try:
        mcp = _create_mcp_server()
    except McpConfigurationError as exc:
        import sys
        print(f"nexus-mcp: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
