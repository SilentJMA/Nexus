"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import ingest_policy
from app.api.routes import router
from app.api.uploads import router as uploads_router
from app.config import load_settings
from app.observability import configure_logging
from app.providers.registry import ProviderRegistry
from app.search.pipeline import SearchPipeline
from app.sync.scheduler import SyncScheduler

# Set up logging as early as possible so lifespan/imports log in the chosen format.
configure_logging()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize shared resources on startup and clean up on shutdown."""
    settings = load_settings()
    ingest_policy.configure(settings.ingestion)

    # Database engine and session factory
    engine = create_async_engine(
        settings.database.url,
        pool_size=settings.database.pool_size,
        max_overflow=settings.database.max_overflow,
        pool_pre_ping=settings.database.pool_pre_ping,
        echo=False,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    # The database updates itself to the schema this code needs — there is no
    # separate migration step to run on install or upgrade.
    from app.schema_sync import ensure_schema
    await ensure_schema(engine, settings.database.url, enabled=settings.database.auto_migrate)

    if not settings.access.scope_by_project:
        logging.getLogger(__name__).warning(
            "Read access is instance-wide: every signed-in user can search and list every "
            "project and source. Set access.scope_by_project: true to limit users to the "
            "projects they are members of (run scripts/grant_all_memberships.py first)."
        )

    # Provider registry
    registry = ProviderRegistry(settings.providers)

    # Store on app state
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.provider_registry = registry
    from app.sso import SsoService
    app.state.sso = SsoService()

    # Load the secret vault from ENCRYPTION_KEY(S). Missing key -> None, and
    # the app boots without encryption (a warning is logged). Sources created
    # under that regime store plaintext; when a key is added later, the data
    # migration path (or a fresh sync-with-write) upgrades them.
    from app.secrets import load_vault_from_env, set_vault
    set_vault(load_vault_from_env())

    # Shared sub-computation cache (query embeddings). Reuses the same Redis as
    # rate limiting when configured; falls back to a bounded in-process LRU.
    from app import cache as embed_cache
    embed_cache.configure(getattr(settings, "redis_url", None))

    # Search pipeline requires a session per request, but we keep a reference
    # to the factory so routes can create pipelines on demand
    app.state.search_pipeline_factory = lambda db: SearchPipeline(
        db, registry, settings.search, session_factory=session_factory,
        graph_enabled=settings.graph.enabled,
    )

    from app.query import QueryOrchestrator
    app.state.query_orchestrator = QueryOrchestrator(registry, settings)

    from app.evals import EvalService
    app.state.eval_service = EvalService(session_factory, registry, settings)

    # Background sync scheduler
    from datetime import timedelta
    scheduler = SyncScheduler(
        session_factory, registry,
        stale_sync_timeout=timedelta(minutes=settings.app.stale_sync_timeout_minutes),
        graph_config=settings.graph,
        max_concurrent_scheduled=settings.sync.max_concurrent_scheduled,
        max_concurrent_manual=settings.sync.max_concurrent_manual,
    )
    scheduler.start()
    app.state.scheduler = scheduler

    retention_task = asyncio.create_task(_retention_loop(app))

    yield

    # Shutdown
    retention_task.cancel()
    await scheduler.stop()
    await registry.close()
    await engine.dispose()
    from app.api.ratelimit import close_redis
    await close_redis()
    from app import cache as embed_cache
    await embed_cache.close()


async def _retention_loop(app: FastAPI) -> None:
    """Purge audit/query log rows past the configured retention, once an hour."""
    from sqlalchemy import text as sql_text

    while True:
        try:
            cfg = app.state.settings.app
            async with app.state.session_factory() as session:
                await session.execute(
                    sql_text(
                        "DELETE FROM audit_log WHERE action = 'query' "
                        "AND created_at < NOW() - make_interval(days => :d)"
                    ),
                    {"d": int(cfg.query_log_retention_days)},
                )
                await session.execute(
                    sql_text(
                        "DELETE FROM audit_log WHERE action <> 'query' "
                        "AND created_at < NOW() - make_interval(days => :d)"
                    ),
                    {"d": int(cfg.audit_log_retention_days)},
                )
                # token_usage retention — driven by cost_caps.usage_retention_days.
                cost_caps = getattr(app.state.settings, "cost_caps", None)
                if cost_caps is not None and cost_caps.usage_retention_days > 0:
                    await session.execute(
                        sql_text(
                            "DELETE FROM token_usage "
                            "WHERE occurred_at < NOW() - make_interval(days => :d)"
                        ),
                        {"d": int(cost_caps.usage_retention_days)},
                    )
                for table, block in (
                    ("query_evaluations", "evals"),
                    ("guardrail_events", "guardrails"),
                ):
                    days = int(getattr(getattr(app.state.settings, block, None), "retention_days", 0) or 0)
                    if days > 0:
                        await session.execute(
                            sql_text(
                                f"DELETE FROM {table} "
                                "WHERE created_at < NOW() - make_interval(days => :d)"
                            ),
                            {"d": days},
                        )
                from app.repositories.sessions import SessionsRepository
                await SessionsRepository(session).purge_expired(
                    idle_minutes=app.state.settings.auth.session_idle_minutes,
                )
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.getLogger(__name__).exception("Retention cleanup failed")
        await asyncio.sleep(3600)


def create_app() -> FastAPI:
    app = FastAPI(
        title="Nexus",
        description="Nexus — Enterprise knowledge base API",
        version="0.2.0-beta.1",
        lifespan=lifespan,
    )

    settings = load_settings()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.server.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Web-tier hardening: security headers + cookie sessions.
    # CSP / X-Frame-Options / HSTS (gated on X-Forwarded-Proto) / etc.
    from app.api.security import SecurityHeadersMiddleware
    app.add_middleware(SecurityHeadersMiddleware)

    # Cookie sessions — used for OIDC callback state and any future
    # browser-side privileged flows. Requires SESSION_SECRET in .env.
    import os as _os
    _session_secret = _os.environ.get("SESSION_SECRET", "").strip()
    if _session_secret and _session_secret != "changeme_session_secret":
        from starlette.middleware.sessions import SessionMiddleware
        app.add_middleware(
            SessionMiddleware,
            secret_key=_session_secret,
            same_site="lax",
            https_only=False,  # per-request gating via X-Forwarded-Proto lives in
                               # SessionMiddleware itself would break local dev; we let
                               # the browser set Secure only over TLS via the reverse
                               # proxy's cookie rewrite. same_site=lax keeps CSRF safe.
            max_age=7 * 24 * 60 * 60,  # 7 days
        )
    else:
        logging.getLogger(__name__).warning(
            "SESSION_SECRET not set (or still the placeholder) — SessionMiddleware "
            "not registered. Cookie-based flows (OIDC callback state) will not work.",
        )

    @app.middleware("http")
    async def db_session_middleware(request: Request, call_next) -> Response:
        """Provide a per-request async database session."""
        session_factory = request.app.state.session_factory
        async with session_factory() as session:
            request.state.db = session
            # Inject a search pipeline scoped to this session
            request.state.search_pipeline = request.app.state.search_pipeline_factory(session)
            response = await call_next(request)
        return response

    from app.repositories.errors import DomainError

    @app.exception_handler(DomainError)
    async def _domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
        """Map any repository invariant violation to its HTTP status once."""
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    app.include_router(router)
    app.include_router(uploads_router)
    from app.api.quality import quality_router
    app.include_router(quality_router)
    from app.api.auth_routes import auth_router
    app.include_router(auth_router)

    # Prometheus /metrics endpoint (no auth — bind to internal network only).
    from app.observability import prometheus_router
    app.include_router(prometheus_router)
    return app


app = create_app()
