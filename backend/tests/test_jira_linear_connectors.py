"""Unit tests for Jira and Linear connector helpers (no network)."""

from __future__ import annotations

import uuid

import pytest

from app.connectors.jira import (
    JiraConnector,
    _adf_to_text,
    _build_jql,
    _issue_to_document,
)
from app.connectors.linear import (
    LinearConnector,
    _issue_to_document as _linear_doc,
)


# ------------------------------------------------------------------ Jira ----


def test_adf_flattens_paragraphs_and_headings() -> None:
    adf = {
        "type": "doc",
        "content": [
            {"type": "heading", "content": [{"type": "text", "text": "Title"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "Body line."}]},
        ],
    }
    text = _adf_to_text(adf)
    assert "Title" in text and "Body line." in text


def test_adf_handles_string_and_none() -> None:
    assert _adf_to_text(None) == ""
    assert _adf_to_text("plain") == "plain"


def test_build_jql_projects_and_since() -> None:
    jql = _build_jql(["ENG", "OPS"], "", "2026-03-05T12:00:00.000+0000")
    assert 'project in ("ENG", "OPS")' in jql
    # JQL date literal (not ISO), stepped back a day for timezone safety.
    assert 'updated >= "2026-03-04 12:00"' in jql
    assert jql.endswith("ORDER BY updated ASC")


def test_build_jql_is_bounded_when_no_filters_are_set() -> None:
    # Jira Cloud's /search/jql rejects unbounded queries.
    assert _build_jql([], "", None) == 'created >= "1970-01-01" ORDER BY updated ASC'


def test_build_jql_quotes_project_keys() -> None:
    assert '"A\\"B"' in _build_jql(['A"B'], "", None)


def test_issue_to_document_composes_content_and_metadata() -> None:
    issue = {
        "key": "ENG-42",
        "fields": {
            "summary": "Fix widget",
            "description": {"type": "doc", "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": "It's broken."}]}
            ]},
            "status": {"name": "Done"},
            "assignee": {"displayName": "Alice"},
            "reporter": {"displayName": "Bob"},
            "priority": {"name": "High"},
            "issuetype": {"name": "Bug"},
            "labels": ["frontend"],
            "created": "2026-01-01T00:00:00.000+0000",
            "updated": "2026-01-02T00:00:00.000+0000",
            "comment": {"comments": [
                {"author": {"displayName": "Carol"}, "body": "PR up."}
            ]},
        },
    }
    doc = _issue_to_document(issue, base_url="https://acme.atlassian.net", tags={"team": "eng"})
    assert doc is not None
    assert "ENG-42" in doc.content and "Fix widget" in doc.content
    assert "It's broken." in doc.content
    assert "Carol: PR up." in doc.content
    assert doc.metadata["status"] == "Done"
    assert doc.metadata["labels"] == ["frontend"]
    assert doc.metadata["url"].endswith("/browse/ENG-42")
    assert doc.metadata["team"] == "eng"


def test_issue_to_document_skips_empty_body() -> None:
    assert _issue_to_document({"key": "X", "fields": {}}, base_url="", tags={}) is None


@pytest.mark.asyncio
async def test_jira_configure_rejects_missing_fields() -> None:
    c = JiraConnector(uuid.uuid4())
    with pytest.raises(ValueError):
        await c.configure({})


# ---------------------------------------------------------------- Linear ----


def test_linear_issue_to_document() -> None:
    node = {
        "id": "abc-uuid",
        "identifier": "ENG-7",
        "title": "Redesign login",
        "description": "Users are confused.",
        "url": "https://linear.app/team/issue/ENG-7",
        "priority": 2,
        "createdAt": "2026-02-01T00:00:00.000Z",
        "updatedAt": "2026-02-02T00:00:00.000Z",
        "state": {"name": "In Progress", "type": "started"},
        "assignee": {"name": "Alice"},
        "creator": {"name": "Bob"},
        "team": {"key": "ENG"},
        "labels": {"nodes": [{"name": "frontend"}, {"name": "design"}]},
        "comments": {"nodes": [
            {"body": "Mocks attached.", "user": {"name": "Carol"}},
        ]},
    }
    doc = _linear_doc(node, tags={"env": "prod"})
    assert doc is not None
    assert "ENG-7" in doc.content and "Redesign login" in doc.content
    assert "Users are confused." in doc.content
    assert "Carol: Mocks attached." in doc.content
    assert doc.metadata["state"] == "In Progress"
    assert set(doc.metadata["labels"]) == {"frontend", "design"}
    assert doc.metadata["url"].endswith("/ENG-7")
    assert doc.metadata["env"] == "prod"


def test_linear_skips_empty_body() -> None:
    assert _linear_doc({"id": "x", "identifier": ""}, tags={}) is None


@pytest.mark.asyncio
async def test_linear_configure_rejects_missing_api_key() -> None:
    c = LinearConnector(uuid.uuid4())
    with pytest.raises(ValueError):
        await c.configure({})
