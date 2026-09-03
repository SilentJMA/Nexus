"""Seed a rich, production-like showcase dataset across ALL source types.

Unlike ``seed_demo_data`` (wiki only), this script populates Slack, Code, Wiki
and Custom sources, multiple projects, a small team, source<->project links,
and ~30 days of realistic query history so the Dashboard, Analytics, Sources,
Projects and Knowledge Base pages all light up for a demo.

It is idempotent: every row it creates is tagged (``metadata.showcase`` or
``details.showcase``) and cleared on re-run, so you can run it repeatedly.

    cd backend && python -m scripts.seed_showcase_data

SECURITY: Slack source config carries NO tokens. Tokens are only ever stored
in the prod database via the API/UI, never in seed files or source control.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import random
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg

# The live dev database is `diekg` (see docker/init + .env). Allow override.
DB_URL = os.environ.get(
    "SEED_DB_URL",
    os.environ.get("DATABASE_URL", "postgresql://ck_user:ck_password@localhost:5432/diekg"),
).replace("postgresql+asyncpg://", "postgresql://")

SHOWCASE_TAG = "showcase"
random.seed(42)  # deterministic embeddings/timestamps across runs

# ---------------------------------------------------------------------------
# Team
# ---------------------------------------------------------------------------

TEAM = [
    ("sarah.chen@nexuskb.io", "Sarah Chen", "admin"),
    ("marcus.rodriguez@nexuskb.io", "Marcus Rodriguez", "member"),
    ("priya.patel@nexuskb.io", "Priya Patel", "member"),
    ("tom.becker@nexuskb.io", "Tom Becker", "member"),
    ("lena.novak@nexuskb.io", "Lena Novak", "viewer"),
]

# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

PROJECTS = [
    ("Engineering", "Backend, infra and platform knowledge"),
    ("Customer Support", "Support playbooks, escalations and known issues"),
    ("Product & Design", "Specs, research and design decisions"),
]

# ---------------------------------------------------------------------------
# Data sources (config carries NO secrets/tokens)
# ---------------------------------------------------------------------------

SOURCES = [
    {
        "name": "Engineering Slack",
        "type": "slack",
        "config": {"workspace": "acme-corp", "channels": ["#engineering", "#backend", "#incidents", "#platform"]},
        "sync_schedule": "*/15 * * * *",
        "sync_status": "idle",
        "last_sync_min_ago": 12,
        "project": "Engineering",
    },
    {
        "name": "Support Slack",
        "type": "slack",
        "config": {"workspace": "acme-corp", "channels": ["#support", "#customer-escalations"]},
        "sync_schedule": "*/15 * * * *",
        "sync_status": "running",
        "last_sync_min_ago": 2,
        "project": "Customer Support",
    },
    {
        "name": "Backend Monorepo",
        "type": "code",
        "config": {"provider": "github", "repo": "acme-corp/backend", "branch": "main", "paths": ["app/", "services/"]},
        "sync_schedule": "0 */6 * * *",
        "sync_status": "idle",
        "last_sync_min_ago": 95,
        "project": "Engineering",
    },
    {
        "name": "Confluence Wiki",
        "type": "wiki",
        "config": {"base_url": "https://acme.atlassian.net/wiki", "spaces": ["ENG", "PROD", "SUP"]},
        "sync_schedule": "0 3 * * *",
        "sync_status": "idle",
        "last_sync_min_ago": 300,
        "project": "Product & Design",
    },
    {
        "name": "Product Handbook",
        "type": "custom",
        "config": {"kind": "url", "url": "https://handbook.acme-corp.internal", "crawl_depth": 2},
        "sync_schedule": "0 4 * * 1",
        "sync_status": "idle",
        "last_sync_min_ago": 720,
        "project": "Product & Design",
    },
    {
        "name": "Runbooks (Uploaded)",
        "type": "custom",
        "config": {"kind": "upload", "files": ["oncall-runbook.pdf", "db-recovery.md", "release-checklist.md"]},
        "sync_schedule": None,
        "sync_status": "error",
        "last_error": "3 of 14 files failed OCR extraction (scanned pages unreadable)",
        "last_sync_min_ago": 180,
        "project": "Customer Support",
    },
]

# ---------------------------------------------------------------------------
# Content per source type. metadata is per-source-type shaped.
# ---------------------------------------------------------------------------

SLACK_DOCS = [
    ("#incidents", "Sarah Chen", "The p99 on /api/query spiked to 4.2s around 14:30. Root cause was the LLM rerank timeout not firing — a provider hang held the request open. Fix: rerank_timeout_s now hard-caps at 4s and falls back to RRF order. Deployed in v1.8.2."),
    ("#backend", "Marcus Rodriguez", "Reminder: all four embedding tables (slack/code/wiki/custom) share the same schema and are unified via the embeddings_unified VIEW. If you add a column, add it to all four + the view or search breaks silently."),
    ("#engineering", "Priya Patel", "We fused 6 retrievers with Reciprocal Rank Fusion at K=60. Bumping K above 60 flattened the ranking and hurt precision@5 in our eval set. Leave it at 60 unless you re-run the eval."),
    ("#platform", "Tom Becker", "pgvector HNSW index is m=16, ef_construction=64. Recall was fine at ef_search=40. Going to 100 doubled latency for ~1% recall — not worth it."),
    ("#incidents", "Sarah Chen", "Postmortem: Slack connector got rate-limited during backfill and marked the source 'error'. The watchdog (_reap_stale_syncs) correctly flipped it after 120min. Added exponential backoff to the connector."),
    ("#backend", "Priya Patel", "Age decay is exponential: score *= 2^(-age_days/half_life). Half-lives are Slack 90d, Code 180d, Wiki 365d. Slack answers should feel 'fresh', wiki should be stable — that's intentional."),
    ("#engineering", "Marcus Rodriguez", "Query planner does NOT call an LLM anymore. Retrievers are picked from the source types present in the project scope. That removed ~600ms of planning latency per query."),
    ("#support", "Lena Novak", "Customer asked why search returned nothing — turned out their project had zero sources linked. Empty project_ids means 'search everything', but a project WITH no sources returns nothing. Worth a UI warning."),
    ("#platform", "Tom Becker", "Redis is only used for rate limiting and the token budget counter right now. The search path does not touch Redis — it's all Postgres."),
    ("#incidents", "Marcus Rodriguez", "The orphaned-sync watchdog runs on startup: every 'running' row is flipped to 'error' with 'interrupted by a backend restart'. If you see a wall of those after a deploy, that's expected."),
    ("#backend", "Sarah Chen", "We cache the query embedding once per request and reuse it across all vector retrievers. Computing it per-retriever was the single biggest waste in the old pipeline."),
    ("#engineering", "Priya Patel", "Source diversity cap: we limit results per source before rerank so one chatty Slack channel can't drown out the wiki. Default cap is 3 per source."),
    ("#support", "Lena Novak", "Escalation SLA: P1 = 1h response, P2 = 4h, P3 = next business day. The on-call rotation is in the Runbooks source now, searchable via the KB."),
    ("#platform", "Tom Becker", "Migration 005 added data_sources.sync_started_at. It's stamped when a sync goes 'running' and cleared on any other status. The stale-sync reaper reads it."),
    ("#backend", "Marcus Rodriguez", "OpenRouter works as a drop-in OpenAI-compatible provider — just set base_url to https://openrouter.ai/api/v1 and use the openai provider. Handy for trying models without new code."),
    ("#engineering", "Sarah Chen", "LLM rerank only kicks in for >=5 fused results. Below that we trust RRF order — reranking 3 docs is pure latency with no ranking benefit."),
    ("#incidents", "Priya Patel", "Heads up: pg_trgm fuzzy match on source names got slow past ~50k rows. Added a GIN trgm index. Fulltext (tsvector) was always fine — this was only the admin source filter."),
    ("#support", "Tom Becker", "Common support answer: to rotate an API key, go to Profile -> API Keys, create a new one, update the client, then revoke the old one. Keys are SHA-256 hashed; we can't recover the plaintext."),
]

CODE_DOCS = [
    ("app/search/pipeline.py", "python", "SearchPipeline.search", "async def search(self, query: str, project_ids: list[str] | None, tools: list[str] | None = None) -> list[SearchResult]:\n    plan = self._plan(project_ids, tools)\n    embedding = await self._embed_once(query)\n    results = await asyncio.gather(*[r.run(query, embedding, project_ids) for r in plan])\n    fused = reciprocal_rank_fusion(results, k=60)\n    return await self._maybe_rerank(query, fused)"),
    ("app/search/fusion.py", "python", "reciprocal_rank_fusion", "def reciprocal_rank_fusion(result_lists, k: int = 60):\n    scores: dict[str, float] = {}\n    for results in result_lists:\n        for rank, item in enumerate(results):\n            scores[item.id] = scores.get(item.id, 0.0) + 1.0 / (k + rank + 1)\n    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)"),
    ("app/providers/rerank.py", "python", "llm_rerank", "async def llm_rerank(query, candidates, provider, timeout_s: float = 4.0):\n    try:\n        scores = await asyncio.wait_for(_score(query, candidates, provider), timeout=timeout_s)\n    except asyncio.TimeoutError:\n        return candidates  # fall back to RRF order\n    return [c for _, c in sorted(zip(scores, candidates), reverse=True)]"),
    ("app/api/auth.py", "python", "get_current_user", "async def get_current_user(request: Request) -> User:\n    api_key = request.headers.get('DK-API-Key')\n    if api_key:\n        return await _user_from_api_key(request.state.db, api_key)\n    bearer = request.headers.get('Authorization', '')\n    if bearer.startswith('Bearer '):\n        return await _user_from_oidc(bearer[7:])\n    raise HTTPException(401, 'Not authenticated')"),
    ("app/connectors/base.py", "python", "Connector", "class Connector(Protocol):\n    async def configure(self, config: dict) -> None: ...\n    async def fetch(self, watermark: dict | None) -> AsyncIterator[Document]: ...\n    def transform(self, raw: Document) -> Chunk: ..."),
    ("app/connectors/web_pipeline.py", "python", "ingest_url", "async def ingest_url(url: str, cfg: CrawlConfig) -> list[Chunk]:\n    if _is_static(url):\n        return await _trafilatura_extract(url)\n    return await _crawl4ai_extract(url, headless=True, pdf=cfg.allow_pdf)"),
    ("app/sync/scheduler.py", "python", "SyncScheduler._reap_stale_syncs", "async def _reap_stale_syncs(self):\n    cutoff = utcnow() - timedelta(minutes=self.stale_timeout_min)\n    stale = await self._db.fetch_running_since(cutoff)\n    for src in stale:\n        if src.id not in self._active:\n            await self._mark_status(src.id, SyncStatus.error, 'sync timed out')"),
    ("app/providers/openai_provider.py", "python", "OpenAIProvider.embed", "async def embed(self, texts: list[str]) -> list[list[float]]:\n    resp = await self._client.post('/embeddings', json={'model': self.model, 'input': texts})\n    resp.raise_for_status()\n    return [d['embedding'] for d in resp.json()['data']]"),
    ("app/models/schema.py", "python", "embeddings_unified", "# embeddings_unified VIEW unions all four per-source tables so one query\n# spans slack/code/wiki/custom. Add a column here AND to all four tables.\nCREATE VIEW embeddings_unified AS\n  SELECT id, source_id, source_ref, content, embedding, 'slack' AS kind FROM slack_embeddings\n  UNION ALL SELECT id, source_id, source_ref, content, embedding, 'code' FROM code_embeddings;"),
    ("services/mcp/server.py", "python", "who_knows", "@tool()\nasync def who_knows(topic: str) -> list[dict]:\n    '''Find people with expertise on a topic from their authored content.'''\n    hits = await search_pipeline.search(topic, project_ids=None)\n    authors = Counter(h.metadata.get('author') for h in hits if h.metadata.get('author'))\n    return [{'name': a, 'signals': n} for a, n in authors.most_common(5)]"),
    ("app/api/routes.py", "python", "get_analytics", "query_volume = await db.execute(text('''\n    SELECT DATE(created_at) AS day, COUNT(*) AS count FROM audit_log\n    WHERE action = 'query' AND created_at >= NOW() - make_interval(days => :d)\n    GROUP BY DATE(created_at) ORDER BY day'''), {'d': days})"),
    ("app/config.py", "python", "load_settings", "def load_settings(path: str = 'config.yaml') -> Settings:\n    raw = _expand_env(yaml.safe_load(open(path)))\n    settings = Settings(**raw)\n    _wire_provider_credentials(settings)  # anthropic.api_key -> capability configs\n    return settings"),
    ("app/search/retrievers.py", "python", "VectorRetriever.run", "async def run(self, query, embedding, project_ids):\n    sql = text('''SELECT id, content, 1 - (embedding <=> :vec) AS score\n        FROM embeddings_unified e JOIN project_sources ps ON ps.source_id = e.source_id\n        WHERE (:all OR ps.project_id = ANY(:pids)) ORDER BY e.embedding <=> :vec LIMIT 20''')\n    return await self._db.fetch(sql, vec=embedding, all=not project_ids, pids=project_ids or [])"),
    ("app/providers/base.py", "python", "LLMProvider", "class LLMProvider(Protocol):\n    async def embed(self, texts: list[str]) -> list[list[float]]: ...\n    async def complete(self, messages: list[Message]) -> AsyncIterator[str]: ...\n    async def rerank(self, query: str, docs: list[str]) -> list[float]: ..."),
    ("app/api/rate_limit.py", "python", "check_rate_limit", "async def check_rate_limit(request: Request, user_id: str):\n    key = f'rl:{user_id}:{int(time.time() // 60)}'\n    count = await redis.incr(key)\n    await redis.expire(key, 60)\n    if count > settings.server.rate_limit_per_min:\n        raise HTTPException(429, 'Rate limit exceeded')"),
]

CUSTOM_DOCS = [
    ("https://handbook.acme-corp.internal/onboarding", "Engineering Onboarding", "New engineers get laptop + SSO on day one. Clone the backend monorepo, run 'make up' to bring up Postgres/Redis/backend/frontend, then 'make migrate'. The KB itself is the fastest way to learn the codebase — ask it 'how does search work?'."),
    ("https://handbook.acme-corp.internal/oncall", "On-Call Runbook", "On-call covers P1/P2 incidents 24/7 on a weekly rotation. First response: check the #incidents channel and the Dashboard source health. Most 'search returns nothing' pages are a source stuck in 'error' — the KB surfaces this on the Sources page."),
    ("https://handbook.acme-corp.internal/security", "Data Security Policy", "All data stays on-premise. Nothing leaves company infrastructure — the LLM providers can be self-hosted (Ollama) for fully air-gapped deployments. API keys are SHA-256 hashed at rest; secrets in config are redacted in the API and encrypted with ENCRYPTION_KEY."),
    ("https://handbook.acme-corp.internal/release", "Release Checklist", "1) Green CI on main. 2) Run migrations in staging. 3) Smoke-test /api/health and one /api/query. 4) Tag the release. 5) Deploy backend then frontend. 6) Watch p99 on the Analytics page for 15 min."),
    ("oncall-runbook.pdf", "DB Recovery Procedure", "If Postgres is down: check disk first (pgvector indexes are large). Restore from the nightly base backup + WAL. After restore, REINDEX the HNSW indexes if vector search returns errors — they don't always survive an unclean shutdown."),
    ("db-recovery.md", "Backup & Restore", "Nightly pg_basebackup to object storage, WAL archived every 5 min. RPO 5 min, RTO ~30 min. Test restores monthly. The embeddings tables dominate backup size — consider excluding and re-embedding for faster DR if source data is retained."),
    ("release-checklist.md", "Frontend Deploy Notes", "The frontend is Next.js 15 (App Router). 'npm run build' does the TypeScript type-check too. Dark mode is a .dark class on <html>; localStorage keys are prefixed 'nexus-'. Ship the frontend AFTER the backend so new API fields exist."),
    ("https://handbook.acme-corp.internal/support/escalation", "Support Escalation Matrix", "P1 (outage): page on-call immediately, 1h response. P2 (degraded): 4h. P3 (question): next business day. Attach the failing query and the project scope — reproduce it in the KB before escalating to engineering."),
    ("https://handbook.acme-corp.internal/providers", "Choosing an LLM Provider", "Embed: OpenAI text-embedding-3-large (or Ollama nomic-embed for on-prem). Synthesize: any strong chat model. Rerank + distill can use a cheaper/faster model. Each of the 4 capabilities routes independently — mix providers freely in config.yaml."),
    ("https://handbook.acme-corp.internal/rbac", "Roles & Permissions", "Three roles: admin (full control incl. Settings + Members), member (query, add sources, manage own keys), viewer (read + query only). Project-level roles refine this within a project. Non-admins see Settings read-only."),
    ("https://handbook.acme-corp.internal/reliability", "Reliability & Sync", "Sources sync on cron schedules with watermark-based incremental fetch — only new/changed content is re-embedded. Failed syncs self-heal: a startup watchdog resets orphaned 'running' rows and a reaper times out stale ones after 120 min."),
    ("https://handbook.acme-corp.internal/faq", "KB FAQ", "Q: Why is my answer stale? A: Slack has a 90-day freshness half-life by design. Q: Can I search across projects? A: Yes — leave the project scope empty to search everything. Q: Where do citations come from? A: every answer links back to the exact source chunk."),
]

# ---------------------------------------------------------------------------
# Realistic query history (weighted -> some become "top queries")
# ---------------------------------------------------------------------------

QUERIES = [
    ("how does the search pipeline work?", 22),
    ("how do I rotate an API key?", 18),
    ("what is the on-call escalation SLA?", 16),
    ("why is my search returning no results?", 15),
    ("how do I add a new data source?", 14),
    ("what LLM provider should we use for embeddings?", 12),
    ("how does reciprocal rank fusion work?", 11),
    ("what is the age decay half-life for slack?", 9),
    ("how do I recover the database?", 8),
    ("who knows about the sync scheduler?", 8),
    ("how do I deploy a release?", 7),
    ("is our data stored on-premise?", 7),
    ("what are the user roles and permissions?", 6),
    ("how does incremental sync work?", 6),
    ("why did the p99 latency spike?", 5),
    ("how do I configure OpenRouter?", 5),
    ("what does the HNSW index configuration mean?", 4),
    ("how do I run migrations?", 4),
    ("what is the token budget limit?", 3),
    ("how do I invite a new team member?", 3),
]


def _random_embedding(dim: int = 1536) -> str:
    vec = [random.gauss(0, 1) for _ in range(dim)]
    norm = sum(x * x for x in vec) ** 0.5 or 1.0
    return "[" + ",".join(f"{x / norm:.6f}" for x in vec) + "]"


import json


async def main() -> None:
    conn = await asyncpg.connect(DB_URL)
    now = datetime.now(timezone.utc)
    try:
        # --- an admin owner for created_by / audit rows -------------------
        owner_id = await conn.fetchval(
            "SELECT id FROM users WHERE role = 'admin' ORDER BY email LIMIT 1"
        )
        if not owner_id:
            owner_id = uuid.uuid4()
            await conn.execute(
                "INSERT INTO users (id, email, name, role) VALUES ($1,$2,$3,'admin')",
                owner_id, "admin@nexuskb.io", "Admin User",
            )

        # --- team --------------------------------------------------------
        user_ids: dict[str, uuid.UUID] = {}
        for email, name, role in TEAM:
            uid = await conn.fetchval("SELECT id FROM users WHERE email=$1", email)
            if not uid:
                uid = uuid.uuid4()
                await conn.execute(
                    "INSERT INTO users (id, email, name, role) VALUES ($1,$2,$3,$4::user_role)",
                    uid, email, name, role,
                )
            user_ids[name] = uid
        print(f"Team: {len(user_ids)} members ensured")

        # --- projects ----------------------------------------------------
        project_ids: dict[str, uuid.UUID] = {}
        # keep any pre-existing projects addressable by name too
        for row in await conn.fetch("SELECT id, name FROM projects"):
            project_ids[row["name"]] = row["id"]
        for name, desc in PROJECTS:
            pid = project_ids.get(name)
            if not pid:
                pid = uuid.uuid4()
                await conn.execute(
                    "INSERT INTO projects (id, name, description, created_by) VALUES ($1,$2,$3,$4)",
                    pid, name, desc, owner_id,
                )
                project_ids[name] = pid
        print(f"Projects: {len(project_ids)} total")

        # --- project members ---------------------------------------------
        member_names = list(user_ids)
        for pname, pid in project_ids.items():
            for name in random.sample(member_names, k=min(3, len(member_names))):
                exists = await conn.fetchval(
                    "SELECT 1 FROM project_members WHERE project_id=$1 AND user_id=$2",
                    pid, user_ids[name],
                )
                if not exists:
                    await conn.execute(
                        "INSERT INTO project_members (project_id, user_id, role) VALUES ($1,$2,'member')",
                        pid, user_ids[name],
                    )

        # --- clear prior showcase embeddings -----------------------------
        for tbl in ("slack_embeddings", "code_embeddings", "custom_embeddings"):
            await conn.execute(
                f"DELETE FROM {tbl} WHERE metadata->>'showcase' = 'true'"
            )

        # --- sources + links + embeddings --------------------------------
        source_ids: dict[str, uuid.UUID] = {}
        for s in SOURCES:
            sid = await conn.fetchval("SELECT id FROM data_sources WHERE name=$1", s["name"])
            last_sync = now - timedelta(minutes=s["last_sync_min_ago"])
            started = last_sync if s["sync_status"] == "running" else None
            if not sid:
                sid = uuid.uuid4()
                await conn.execute(
                    "INSERT INTO data_sources (id, type, name, config, sync_schedule, sync_status, last_sync_at, last_error, sync_started_at) "
                    "VALUES ($1,$2::source_type,$3,$4::jsonb,$5,$6::sync_status,$7,$8,$9)",
                    sid, s["type"], s["name"], json.dumps(s["config"]), s.get("sync_schedule"),
                    s["sync_status"], last_sync, s.get("last_error"), started,
                )
            else:
                await conn.execute(
                    "UPDATE data_sources SET config=$2::jsonb, sync_schedule=$3, sync_status=$4::sync_status, "
                    "last_sync_at=$5, last_error=$6, sync_started_at=$7 WHERE id=$1",
                    sid, json.dumps(s["config"]), s.get("sync_schedule"), s["sync_status"],
                    last_sync, s.get("last_error"), started,
                )
            source_ids[s["name"]] = sid

            # link to its project
            pid = project_ids.get(s["project"])
            if pid:
                linked = await conn.fetchval(
                    "SELECT 1 FROM project_sources WHERE project_id=$1 AND source_id=$2", pid, sid
                )
                if not linked:
                    await conn.execute(
                        "INSERT INTO project_sources (project_id, source_id) VALUES ($1,$2)", pid, sid
                    )
        print(f"Sources: {len(source_ids)} ensured and linked")

        # --- slack embeddings --------------------------------------------
        slack_sid = source_ids["Engineering Slack"]
        for i, (channel, author, text_) in enumerate(SLACK_DOCS):
            ts = now - timedelta(days=random.randint(1, 60), hours=random.randint(0, 23))
            meta = {"showcase": True, "channel": channel, "author": author,
                    "permalink": f"https://acme-corp.slack.com/archives/C0{i:03d}/p{int(ts.timestamp())}"}
            await conn.execute(
                "INSERT INTO slack_embeddings (id, source_id, source_ref, embedding, content, raw_summary, metadata) "
                "VALUES ($1,$2,$3,$4::vector,$5,$6,$7::jsonb)",
                uuid.uuid4(), slack_sid, meta["permalink"], _random_embedding(),
                f"[{channel}] {author}: {text_}", text_[:120], json.dumps(meta),
            )
        print(f"Slack: {len(SLACK_DOCS)} messages")

        # --- code embeddings ---------------------------------------------
        code_sid = source_ids["Backend Monorepo"]
        for path, lang, symbol, code in CODE_DOCS:
            meta = {"showcase": True, "repo": "acme-corp/backend", "path": path,
                    "language": lang, "symbol": symbol,
                    "url": f"https://github.com/acme-corp/backend/blob/main/{path}"}
            await conn.execute(
                "INSERT INTO code_embeddings (id, source_id, source_ref, embedding, content, raw_summary, metadata) "
                "VALUES ($1,$2,$3,$4::vector,$5,$6,$7::jsonb)",
                uuid.uuid4(), code_sid, f"{path}#{symbol}", _random_embedding(),
                code, f"{symbol} in {path}", json.dumps(meta),
            )
        print(f"Code: {len(CODE_DOCS)} chunks")

        # --- custom embeddings (split across the two custom sources) ------
        handbook_sid = source_ids["Product Handbook"]
        runbook_sid = source_ids["Runbooks (Uploaded)"]
        for ref, title, body in CUSTOM_DOCS:
            is_upload = not ref.startswith("http")
            sid = runbook_sid if is_upload else handbook_sid
            meta = {"showcase": True, "title": title,
                    ("filename" if is_upload else "url"): ref}
            await conn.execute(
                "INSERT INTO custom_embeddings (id, source_id, source_ref, embedding, content, raw_summary, metadata) "
                "VALUES ($1,$2,$3,$4::vector,$5,$6,$7::jsonb)",
                uuid.uuid4(), sid, ref, _random_embedding(),
                f"{title}\n\n{body}", title, json.dumps(meta),
            )
        print(f"Custom: {len(CUSTOM_DOCS)} documents")

        # --- query history (audit_log) -----------------------------------
        await conn.execute("DELETE FROM audit_log WHERE details->>'showcase' = 'true'")
        actor_ids = [owner_id] + list(user_ids.values())
        eng_pid = project_ids.get("Engineering")
        rows = 0
        for qtext, weight in QUERIES:
            for _ in range(weight):
                # bias recent days so the volume chart trends upward
                day_offset = int(abs(random.gauss(0, 10))) % 30
                created = now - timedelta(days=day_offset, hours=random.randint(0, 23),
                                          minutes=random.randint(0, 59))
                scope = [str(eng_pid)] if (eng_pid and random.random() < 0.4) else []
                details = {"showcase": True, "query": qtext,
                           "results": random.randint(2, 8), "project_ids": scope}
                await conn.execute(
                    "INSERT INTO audit_log (id, user_id, action, resource, details, created_at) "
                    "VALUES ($1,$2,'query',$3,$4::jsonb,$5)",
                    uuid.uuid4(), random.choice(actor_ids),
                    f"conversations/{uuid.uuid4()}", json.dumps(details), created,
                )
                rows += 1
        print(f"Query history: {rows} audit rows over 30 days")

        # --- summary -----------------------------------------------------
        counts = await conn.fetchrow(
            "SELECT (SELECT count(*) FROM data_sources) s, (SELECT count(*) FROM projects) p, "
            "(SELECT count(*) FROM users) u, "
            "(SELECT count(*) FROM slack_embeddings)+(SELECT count(*) FROM code_embeddings)"
            "+(SELECT count(*) FROM wiki_embeddings)+(SELECT count(*) FROM custom_embeddings) docs"
        )
        print("\n=== Showcase seed complete ===")
        print(f"  sources={counts['s']}  projects={counts['p']}  users={counts['u']}  documents={counts['docs']}")
        print("  All 4 source types populated; Analytics + Dashboard now have data.")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
