"""Unit tests for the notification feed derivation.

`derive()` is pure over already-fetched rows, so these use lightweight fake
source/audit objects and a fixed `now` -- no DB, no HTTP, no ORM session.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.models.schema import SyncStatus
from app.notifications import DEFAULT_NOTIFICATION_PREFS, derive, prefs_for

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
ALL_ON = {**DEFAULT_NOTIFICATION_PREFS, "sync_failures": True, "stale_sources": True, "new_sources": True}


def _source(**kw):
    base = dict(id="s1", name="Repo", sync_status=SyncStatus.idle, last_sync_at=None,
                sync_schedule="0 * * * *", last_error=None)
    base.update(kw)
    return SimpleNamespace(**base)


def _audit(**kw):
    base = dict(id="a1", action="update_settings", details={}, resource="settings", created_at=NOW)
    base.update(kw)
    return SimpleNamespace(**base)


# --- prefs -----------------------------------------------------------------


def test_prefs_for_merges_over_defaults() -> None:
    merged = prefs_for({"notifications": {"new_sources": True}})
    assert merged["new_sources"] is True
    assert merged["sync_failures"] == DEFAULT_NOTIFICATION_PREFS["sync_failures"]


def test_prefs_for_handles_missing() -> None:
    assert prefs_for(None) == DEFAULT_NOTIFICATION_PREFS
    assert prefs_for({}) == DEFAULT_NOTIFICATION_PREFS


# --- source classification -------------------------------------------------


def test_error_source_produces_error_item() -> None:
    src = _source(sync_status=SyncStatus.error, last_error="boom", last_sync_at=NOW - timedelta(hours=1))
    items, _ = derive(sources=[src], audit_rows=[], prefs=ALL_ON, read_at=None, now=NOW)
    assert len(items) == 1
    assert items[0]["kind"] == "error"
    assert "Sync failed" in items[0]["title"]


def test_error_suppressed_when_pref_off() -> None:
    src = _source(sync_status=SyncStatus.error, last_error="boom", last_sync_at=None)
    prefs = {**ALL_ON, "sync_failures": False}
    items, _ = derive(sources=[src], audit_rows=[], prefs=prefs, read_at=None, now=NOW)
    assert items == []


def test_stale_source_warns() -> None:
    src = _source(sync_status=SyncStatus.idle, last_sync_at=NOW - timedelta(hours=30))
    items, _ = derive(sources=[src], audit_rows=[], prefs=ALL_ON, read_at=None, now=NOW)
    assert len(items) == 1
    assert items[0]["kind"] == "warning"


def test_recent_idle_source_reports_completed() -> None:
    src = _source(sync_status=SyncStatus.idle, last_sync_at=NOW - timedelta(hours=1))
    items, _ = derive(sources=[src], audit_rows=[], prefs=ALL_ON, read_at=None, now=NOW)
    assert len(items) == 1
    assert items[0]["kind"] == "success"


def test_stale_precedes_completed() -> None:
    # 30h old + idle is both <7d (completed) and >24h (stale); stale wins.
    src = _source(sync_status=SyncStatus.idle, last_sync_at=NOW - timedelta(hours=30))
    items, _ = derive(sources=[src], audit_rows=[], prefs=ALL_ON, read_at=None, now=NOW)
    assert items[0]["kind"] == "warning"


# --- audit mapping ---------------------------------------------------------


def test_audit_row_mapped() -> None:
    a = _audit(action="update_settings", created_at=NOW)
    items, _ = derive(sources=[], audit_rows=[a], prefs=ALL_ON, read_at=None, now=NOW)
    assert items[0]["kind"] == "info"
    assert items[0]["title"] == "Update settings"


def test_create_source_audit_respects_new_sources_pref() -> None:
    a = _audit(action="create_source", details={"name": "New Repo"}, created_at=NOW)
    on, _ = derive(sources=[], audit_rows=[a], prefs={**ALL_ON, "new_sources": True}, read_at=None, now=NOW)
    off, _ = derive(sources=[], audit_rows=[a], prefs={**ALL_ON, "new_sources": False}, read_at=None, now=NOW)
    assert len(on) == 1 and on[0]["description"] == "New Repo"
    assert off == []


# --- read-state, sort, cap -------------------------------------------------


def test_read_state_and_unread_count() -> None:
    old = _audit(id="old", created_at=NOW - timedelta(hours=2))
    new = _audit(id="new", created_at=NOW)
    read_at = NOW - timedelta(hours=1)
    items, unread = derive(sources=[], audit_rows=[old, new], prefs=ALL_ON, read_at=read_at, now=NOW)
    by_id = {it["id"]: it for it in items}
    assert by_id["audit-old"]["read"] is True   # created before read_at
    assert by_id["audit-new"]["read"] is False
    assert unread == 1


def test_sorted_newest_first_and_capped() -> None:
    rows = [_audit(id=str(i), created_at=NOW - timedelta(minutes=i)) for i in range(30)]
    items, _ = derive(sources=[], audit_rows=rows, prefs=ALL_ON, read_at=None, now=NOW)
    assert len(items) == 20  # capped
    assert items[0]["id"] == "audit-0"  # newest first
    assert items[0]["created_at"] == NOW.isoformat()
