"""Notification feed derivation.

The notification list is *derived*, not stored: it classifies each data source
by sync state, folds in the user's recent audit events, applies the user's
preferences, computes read-state, and sorts/caps the result. That decision logic
lived inline in the `/notifications` handler, reachable only through HTTP + a
live DB.

`derive()` is a pure function over already-fetched rows, so every rule — the
stale threshold, the error/completed classification, read-state — is
unit-testable with an injectable `now` and plain objects.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.models.schema import SyncStatus

# A source that hasn't synced in this many hours (and has a schedule) is "stale".
STALE_AFTER_HOURS = 24

DEFAULT_NOTIFICATION_PREFS: dict[str, bool] = {
    "sync_failures": True,
    "stale_sources": True,
    "new_sources": False,
    "rate_limits": True,
    "weekly_report": True,
}

# How many notifications the feed returns, newest first.
MAX_ITEMS = 20


def prefs_for(user_preferences: dict[str, Any] | None) -> dict[str, bool]:
    """Merge a user's saved notification prefs over the defaults."""
    prefs = (user_preferences or {}).get("notifications") or {}
    return {**DEFAULT_NOTIFICATION_PREFS, **{k: bool(v) for k, v in prefs.items()}}


def derive(
    *,
    sources: list[Any],
    audit_rows: list[Any],
    prefs: dict[str, bool],
    read_at: datetime | None,
    now: datetime,
) -> tuple[list[dict[str, Any]], int]:
    """Build the notification feed. Returns (items, unread_count).

    `sources` and `audit_rows` are already-fetched rows; this function performs
    no IO. `created_at` in the returned items is ISO-formatted.
    """
    items: list[dict[str, Any]] = []

    for s in sources:
        ts = s.last_sync_at or now
        if s.sync_status == SyncStatus.error and prefs["sync_failures"]:
            items.append({
                "id": f"sync-error-{s.id}",
                "kind": "error",
                "title": f"Sync failed: {s.name}",
                "description": (s.last_error or "The last sync attempt returned an error.")[:160],
                "created_at": ts,
                "href": "/sources",
            })
        elif (
            prefs["stale_sources"]
            and s.sync_schedule
            and s.last_sync_at
            and now - s.last_sync_at > timedelta(hours=STALE_AFTER_HOURS)
        ):
            items.append({
                "id": f"stale-{s.id}",
                "kind": "warning",
                "title": f"{s.name} hasn't synced recently",
                "description": f"Last successful sync was {int((now - s.last_sync_at).total_seconds() // 3600)}h ago.",
                "created_at": ts,
                "href": "/sources",
            })
        elif s.last_sync_at and now - s.last_sync_at < timedelta(days=7) and s.sync_status == SyncStatus.idle:
            items.append({
                "id": f"sync-ok-{s.id}-{int(s.last_sync_at.timestamp())}",
                "kind": "success",
                "title": f"Sync completed: {s.name}",
                "description": f"{s.name} is up to date.",
                "created_at": s.last_sync_at,
                "href": "/sources",
            })

    for a in audit_rows:
        if a.action == "create_source" and not prefs["new_sources"]:
            continue
        items.append({
            "id": f"audit-{a.id}",
            "kind": "info",
            "title": a.action.replace("_", " ").capitalize(),
            "description": (a.details or {}).get("name") or a.resource,
            "created_at": a.created_at or now,
            "href": "/sources" if a.action == "create_source" else "/profile?tab=activity",
        })

    items.sort(key=lambda x: x["created_at"], reverse=True)
    items = items[:MAX_ITEMS]
    for it in items:
        created = it["created_at"]
        it["read"] = bool(read_at and created <= read_at)
        it["created_at"] = created.isoformat()

    unread = sum(1 for it in items if not it["read"])
    return items, unread
