"""Unit tests for the SettingsStore.

These exercise the two halves of the config-round-trip contract that used to be
untestable without an admin HTTP round-trip: redaction on the read side, and the
secret-preservation + clamping rules on the write side. `view` and `merge` are
pure/static, so no app, DB, or FastAPI is involved. `apply` is tested against a
temp YAML file.
"""

from __future__ import annotations

from pathlib import Path

from app.settings_store import SettingsStore, SettingsUpdateRequest


# --- redaction -------------------------------------------------------------


def test_redact_previews_or_masks() -> None:
    assert SettingsStore.redact("") == ""
    assert SettingsStore.redact("abcdefgh") == "abcd****"  # first 4 + mask
    assert SettingsStore.redact("abc") == "****"  # too short to preview


def test_is_secret_placeholder() -> None:
    assert SettingsStore.is_secret_placeholder("") is True
    assert SettingsStore.is_secret_placeholder("sk-ab****") is True  # redacted preview
    assert SettingsStore.is_secret_placeholder(None) is True  # non-str
    assert SettingsStore.is_secret_placeholder("sk-real-value") is False


# --- merge: the secret-preservation rule -----------------------------------


def test_merge_preserves_stored_api_key_on_placeholder() -> None:
    raw = {"providers": {"embed": {"provider": "openai", "model": "m", "api_key": "sk-STORED"}}}
    body = SettingsUpdateRequest(providers={"embed": {"model": "m2", "api_key": "sk-S****"}})

    merged = SettingsStore.merge(raw, body)
    # Placeholder must NOT overwrite the stored secret; other fields update.
    assert merged["providers"]["embed"]["api_key"] == "sk-STORED"
    assert merged["providers"]["embed"]["model"] == "m2"


def test_merge_writes_a_real_api_key() -> None:
    raw = {"providers": {"embed": {"api_key": "sk-OLD"}}}
    body = SettingsUpdateRequest(providers={"embed": {"api_key": "sk-NEW-real"}})

    merged = SettingsStore.merge(raw, body)
    assert merged["providers"]["embed"]["api_key"] == "sk-NEW-real"


def test_merge_preserves_oidc_client_secret_on_placeholder() -> None:
    raw = {"auth": {"oidc": {"client_secret": "shhh"}}}
    body = SettingsUpdateRequest(auth={"oidc_client_secret": "****"})
    merged = SettingsStore.merge(raw, body)
    assert merged["auth"]["oidc"]["client_secret"] == "shhh"


# --- merge: coercion & clamping --------------------------------------------


def test_merge_clamps_and_coerces() -> None:
    body = SettingsUpdateRequest(
        app={"query_log_retention_days": 0},  # clamped up to 1
        search={"rrf_k": "60", "rerank_timeout_s": 0.1, "retriever_weights": {"vector": "2", "bogus": "9"}},
        auth={"invite_expiry_days": 9999},  # clamped down to 365
    )
    merged = SettingsStore.merge({}, body)
    assert merged["app"]["query_log_retention_days"] == 1
    assert merged["search"]["rrf_k"] == 60  # coerced to int
    assert merged["search"]["rerank_timeout_s"] == 0.5  # clamped to floor
    # unknown retriever weight dropped, known one coerced to float
    assert merged["search"]["retriever_weights"] == {"vector": 2.0}
    assert merged["auth"]["invite_expiry_days"] == 365


def test_merge_normalizes_cors_and_domains() -> None:
    body = SettingsUpdateRequest(
        server={"cors_origins": "http://a.com, http://b.com\nhttp://c.com"},
        auth={"invite_allowed_domains": "@Corp.com"},
    )
    merged = SettingsStore.merge({}, body)
    assert merged["server"]["cors_origins"] == ["http://a.com", "http://b.com", "http://c.com"]
    assert merged["auth"]["invite_allowed_domains"] == ["corp.com"]


def test_merge_only_touches_sent_sections() -> None:
    raw = {"app": {"name": "Keep"}, "server": {"port": 8000}}
    merged = SettingsStore.merge(raw, SettingsUpdateRequest(app={"url": "https://x"}))
    assert merged["app"]["name"] == "Keep"  # untouched
    assert merged["app"]["url"] == "https://x"
    assert merged["server"] == {"port": 8000}  # untouched section preserved


# --- apply: round-trip through a file ---------------------------------------


def test_apply_round_trips_through_yaml(tmp_path: Path) -> None:
    cfg = tmp_path / "config.yaml"
    cfg.write_text("providers:\n  embed:\n    api_key: sk-STORED\n")
    store = SettingsStore(cfg)

    store.apply(SettingsUpdateRequest(providers={"embed": {"model": "new", "api_key": "sk-S****"}}))

    reloaded = store.load()
    assert reloaded["providers"]["embed"]["api_key"] == "sk-STORED"  # placeholder ignored
    assert reloaded["providers"]["embed"]["model"] == "new"


def test_apply_missing_file_raises(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "does-not-exist.yaml")
    try:
        store.apply(SettingsUpdateRequest(app={"name": "x"}))
        assert False, "expected FileNotFoundError"
    except FileNotFoundError:
        pass
