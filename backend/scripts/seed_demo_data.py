"""Seed the database with demo content so the knowledge base has data to search.

Usage:
    cd backend && python -m scripts.seed_demo_data
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import random
import uuid
from datetime import datetime, timezone

import asyncpg

DB_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://ck_user:ck_password@localhost:5432/nexus",
)

DEMO_USER_EMAIL = "demo@nexus.local"
DEMO_PROJECT_NAME = "Cerebras KB"
DEMO_API_KEY = "dk-demo-key-seed-0000000000000000"

WIKI_DOCS = [
    {
        "title": "System Architecture Overview",
        "source_ref": "wiki://architecture/overview",
        "content": (
            "DieKG (Nexus) is a self-hosted enterprise knowledge base with hybrid search, "
            "pluggable LLM providers, and multi-source ingestion. The system consists of three main layers: "
            "1) A FastAPI backend (Python 3.12) with async SQLAlchemy 2.0 and asyncpg for PostgreSQL. "
            "2) A Next.js 15 frontend with Tailwind CSS v4 and the Metronic design system. "
            "3) PostgreSQL 17 with pgvector for vector similarity search and pg_trgm for trigram text search. "
            "The architecture follows a provider abstraction pattern where 4 LLM capabilities "
            "(embed, distill, rerank, synthesize) are independently routed to providers like Anthropic, "
            "OpenAI, or Ollama via a ProviderRegistry. The search pipeline uses 6 parallel retrievers "
            "fused via Reciprocal Rank Fusion (RRF) with K=60, followed by LLM-based reranking."
        ),
    },
    {
        "title": "Authentication & Authorization",
        "source_ref": "wiki://auth/overview",
        "content": (
            "Authentication in DieKG supports two methods: API key authentication and OIDC (OpenID Connect). "
            "API keys are passed via the DK-API-Key header and validated by comparing SHA-256 hashes. "
            "Each API key is associated with a user and optionally scoped to a project. "
            "OIDC JWT tokens are passed via the Authorization: Bearer header. "
            "Role-based access control supports three roles: admin, member, and viewer. "
            "Project-level roles (admin, member, viewer) provide fine-grained access within projects. "
            "The get_current_user() dependency resolves the authenticated user from either auth method. "
            "The require_role() dependency enforces role-based authorization on endpoints."
        ),
    },
    {
        "title": "Search Pipeline Design",
        "source_ref": "wiki://search/pipeline",
        "content": (
            "The search pipeline in DieKG uses a multi-strategy retrieval approach with 6 parallel retrievers: "
            "vector search (pgvector cosine similarity), fulltext search (tsvector with IDF boosting), "
            "code search (vector similarity on code embeddings), thread summary search, "
            "Slack full-text search, and wiki vector search. Results from all retrievers are fused using "
            "Reciprocal Rank Fusion (RRF) with configurable per-retriever weights. After fusion, "
            "age decay is applied using exponential decay (score *= 2^(-age_days / half_life)) with "
            "source-type-specific half-lives (Slack: 90 days, Wiki: 365 days, Code: 180 days). "
            "Source diversity is enforced by capping results per source. The top results are then "
            "LLM-reranked using a prompt-based 0-10 scoring system before context expansion."
        ),
    },
    {
        "title": "API Endpoints Reference",
        "source_ref": "wiki://api/endpoints",
        "content": (
            "The DieKG REST API exposes the following endpoints: "
            "GET /api/health - Health check (no auth required). "
            "POST /api/query - SSE streaming search and synthesis (requires auth). "
            "GET /api/sources - List all data sources (requires auth). "
            "POST /api/sources - Create a new data source (requires auth). "
            "GET /api/projects - List all projects (requires auth). "
            "POST /api/projects - Create a new project (requires auth). "
            "GET /api/stats - Dashboard statistics (requires auth). "
            "GET /api/settings - Application settings (requires auth). "
            "PUT /api/settings - Update settings (requires admin). "
            "GET /api/analytics - Analytics data (requires auth). "
            "POST /api/uploads - Upload files (requires auth). "
            "POST /api/keys - Create API key (requires auth). "
            "The query endpoint streams Server-Sent Events (SSE) with event types: "
            "status, evidence, token, done, and error."
        ),
    },
    {
        "title": "Data Sources & Connectors",
        "source_ref": "wiki://sources/connectors",
        "content": (
            "DieKG supports 4 data source types: Slack, Code (GitHub), Wiki, and Custom. "
            "Each source type has a dedicated connector that implements the Connector protocol "
            "with configure(), fetch(watermark), and transform() methods. "
            "The Slack connector ingests messages and threads from configured channels. "
            "The GitHub connector fetches repository content via the REST API. "
            "The Custom connector supports URL scraping and local file ingestion. "
            "All connectors use watermark-based incremental sync to only fetch new or updated content. "
            "Each source type has its own embedding table (slack_embeddings, code_embeddings, etc.) "
            "with identical schemas, unified via a PostgreSQL VIEW called embeddings_unified. "
            "The SyncScheduler runs connectors on configurable cron schedules."
        ),
    },
    {
        "title": "Frontend Pages & Components",
        "source_ref": "wiki://frontend/pages",
        "content": (
            "The DieKG frontend is built with Next.js 15 and Tailwind CSS v4. It has 7 pages: "
            "Dashboard (/) - Stats cards, recent queries, source health overview. "
            "Knowledge Base (/query) - Chat interface with SSE streaming, inline markdown, citations panel. "
            "Sources (/sources) - Data source management with sortable/filterable table, Add Source modal. "
            "Projects (/projects) - Project card grid with member and source counts. "
            "Analytics (/analytics) - Query volume charts, response times, source usage metrics. "
            "Settings (/settings) - 5-tab settings (General, LLM Providers, Search, Auth, Notifications). "
            "Profile (/profile) - 3-tab profile (Info, API Keys, Activity). "
            "The Metronic design system uses Inter font, indigo primary color, and supports dark mode."
        ),
    },
    {
        "title": "Database Schema",
        "source_ref": "wiki://database/schema",
        "content": (
            "The DieKG database uses PostgreSQL 17 with pgvector and pg_trgm extensions. "
            "There are 12 tables: users, projects, project_sources (join table), project_members, "
            "data_sources, api_keys, audit_log, term_stats, slack_embeddings, code_embeddings, "
            "wiki_embeddings, and custom_embeddings. "
            "Key enums: SourceType (slack/code/wiki/custom), UserRole (admin/member/viewer), "
            "SyncStatus (idle/running/error), ProjectMemberRole (admin/member/viewer). "
            "Embedding tables use vector(1536) columns with HNSW indexes (m=16, ef_construction=64) "
            "for approximate nearest neighbor search. GIN indexes on JSONB metadata columns "
            "enable efficient metadata filtering. The embeddings_unified VIEW provides a single "
            "query interface across all 4 embedding tables."
        ),
    },
    {
        "title": "LLM Provider Configuration",
        "source_ref": "wiki://config/providers",
        "content": (
            "DieKG uses a provider abstraction with 4 capabilities: embed, distill, rerank, and synthesize. "
            "Each capability is independently routed to a provider via config.yaml. "
            "Supported providers: Anthropic (Claude models via Messages API), "
            "OpenAI (GPT models and compatible APIs like OpenRouter), "
            "and Ollama (local models via /api/chat and /api/embeddings). "
            "Configuration example in config.yaml: providers.synthesize.provider: openai, "
            "providers.synthesize.model: gpt-4, providers.embed.provider: openai, "
            "providers.embed.model: text-embedding-3-large. "
            "Provider credentials are set per-provider section (anthropic.api_key, openai.api_key) "
            "and automatically wired into capability configs by load_settings(). "
            "OpenRouter can be used as an OpenAI-compatible proxy by setting base_url to https://openrouter.ai/api/v1."
        ),
    },
    {
        "title": "Deployment Guide",
        "source_ref": "wiki://ops/deployment",
        "content": (
            "DieKG can be deployed using Docker Compose or directly on bare metal. "
            "Docker Compose deployment: 'make up' starts all services (PostgreSQL, Redis, backend, frontend). "
            "The docker/init.sql script initializes pgvector and pg_trgm extensions. "
            "Bare metal deployment requires: PostgreSQL 17 with pgvector extension, "
            "Python 3.12 with the backend dependencies, Node.js 18+ for the frontend, "
            "and optionally Redis for caching. "
            "Database migrations are run via 'make migrate' (Alembic). "
            "Environment variables are configured in .env file. "
            "Key env vars: DATABASE_URL, OPENROUTER_API_KEY (or ANTHROPIC_API_KEY/OPENAI_API_KEY), "
            "OIDC_CLIENT_ID/SECRET, SESSION_SECRET, ENCRYPTION_KEY. "
            "The backend runs on port 8000, frontend on port 3000."
        ),
    },
    {
        "title": "MCP Server Tools",
        "source_ref": "wiki://mcp/tools",
        "content": (
            "DieKG includes an MCP (Model Context Protocol) server with 7 tools: "
            "search - Full hybrid search across all sources with RRF fusion. "
            "search_slack - Slack-specific search across channels and threads. "
            "search_code - Search code repositories by content or file name. "
            "search_wiki - Search wiki and documentation sources. "
            "who_knows - Find team members with expertise on a topic based on their activity. "
            "recent_prs - List recent pull requests from connected GitHub repositories. "
            "ripgrep_code - Regex search over code repositories using ripgrep. "
            "The MCP server allows Claude Desktop or other MCP clients to query the knowledge base directly."
        ),
    },
]


def _random_embedding(dim: int = 1536) -> list[float]:
    vec = [random.gauss(0, 1) for _ in range(dim)]
    norm = sum(x * x for x in vec) ** 0.5
    return [x / norm for x in vec]


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


async def main() -> None:
    conn = await asyncpg.connect(DB_URL)
    try:
        user_id = await conn.fetchval(
            "SELECT id FROM users WHERE email = $1", DEMO_USER_EMAIL
        )
        if not user_id:
            user_id = uuid.uuid4()
            await conn.execute(
                "INSERT INTO users (id, email, name, role) VALUES ($1, $2, $3, 'admin')",
                user_id, DEMO_USER_EMAIL, "Demo User",
            )
            print(f"Created demo user: {DEMO_USER_EMAIL}")

        key_hash = _hash_key(DEMO_API_KEY)
        existing_key = await conn.fetchval(
            "SELECT id FROM api_keys WHERE key_hash = $1", key_hash
        )
        if not existing_key:
            await conn.execute(
                "INSERT INTO api_keys (id, user_id, name, key_hash, key_prefix) VALUES ($1, $2, $3, $4, $5)",
                uuid.uuid4(), user_id, "demo-seed-key", key_hash, DEMO_API_KEY[:12],
            )
            print(f"Created demo API key: {DEMO_API_KEY[:12]}...")

        project_id = await conn.fetchval(
            "SELECT id FROM projects WHERE name = $1", DEMO_PROJECT_NAME
        )
        if not project_id:
            project_id = uuid.uuid4()
            await conn.execute(
                "INSERT INTO projects (id, name, description, created_by) VALUES ($1, $2, $3, $4)",
                project_id, DEMO_PROJECT_NAME, "Main knowledge base project", user_id,
            )
            print(f"Created demo project: {DEMO_PROJECT_NAME}")

        source_id = await conn.fetchval(
            "SELECT id FROM data_sources WHERE name = 'Internal Wiki'"
        )
        if not source_id:
            source_id = uuid.uuid4()
            await conn.execute(
                "INSERT INTO data_sources (id, type, name, config, sync_status) "
                "VALUES ($1, 'wiki', 'Internal Wiki', '{}'::jsonb, 'idle')",
                source_id,
            )
            print("Created wiki data source")

        linked = await conn.fetchval(
            "SELECT 1 FROM project_sources WHERE project_id = $1 AND source_id = $2",
            project_id, source_id,
        )
        if not linked:
            await conn.execute(
                "INSERT INTO project_sources (project_id, source_id) VALUES ($1, $2)",
                project_id, source_id,
            )
            print("Linked wiki source to project")

        existing_count = await conn.fetchval(
            "SELECT count(*) FROM wiki_embeddings WHERE source_id = $1", source_id
        )
        if existing_count and existing_count >= len(WIKI_DOCS):
            print(f"Wiki embeddings already seeded ({existing_count} docs), skipping")
        else:
            if existing_count:
                await conn.execute(
                    "DELETE FROM wiki_embeddings WHERE source_id = $1", source_id
                )
            for doc in WIKI_DOCS:
                embedding = _random_embedding()
                embedding_str = "[" + ",".join(str(v) for v in embedding) + "]"
                await conn.execute(
                    "INSERT INTO wiki_embeddings (id, source_id, source_ref, embedding, content, raw_summary, metadata) "
                    "VALUES ($1, $2, $3, $4::vector, $5, $6, $7::jsonb)",
                    uuid.uuid4(),
                    source_id,
                    doc["source_ref"],
                    embedding_str,
                    doc["content"],
                    doc.get("title", ""),
                    '{"seeded": true}',
                )
            print(f"Seeded {len(WIKI_DOCS)} wiki documents")

        total_docs = len(WIKI_DOCS)
        await conn.execute(
            "INSERT INTO term_stats (term, df, total_docs) VALUES ('_total', $1, $1) "
            "ON CONFLICT (term) DO UPDATE SET df = $1, total_docs = $1",
            total_docs,
        )

        print(f"\nSeed complete! Project '{DEMO_PROJECT_NAME}' has {len(WIKI_DOCS)} searchable documents.")
        print(f"API key for testing: {DEMO_API_KEY}")
        print(f"Project ID: {project_id}")

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
