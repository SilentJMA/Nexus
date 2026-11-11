"""Who may read data about other users (C03).

The audit log and other people's question text are for administrators. The
role table at the bottom pins every endpoint that returns data about other
users, so a new one cannot quietly ship open to everyone.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy import text

from tests.test_access_control import role_headers  # noqa: F401  (fixture)


@pytest_asyncio.fixture(loop_scope="session")
async def two_questions(engine, setup_test_data, role_headers):  # noqa: F811
    """The admin and the member have each asked one question."""
    async with engine.begin() as conn:
        member_id = (await conn.execute(
            text("SELECT id FROM users WHERE email = 'member@nexuskb.dev'"))).scalar_one()
        for uid, q in ((setup_test_data["user_id"], "admin question"), (member_id, "member question")):
            await conn.execute(
                text("INSERT INTO audit_log (id, user_id, action, resource, details) "
                     "VALUES (gen_random_uuid(), :u, 'query', 'conversations/x', CAST(:d AS jsonb))"),
                {"u": uid, "d": f'{{"query": "{q}"}}'},
            )
    yield
    async with engine.begin() as conn:
        await conn.execute(text(
            "DELETE FROM audit_log WHERE details->>'query' IN ('admin question', 'member question')"))


async def test_audit_log_is_admin_only(client, auth_headers, role_headers) -> None:  # noqa: F811
    assert (await client.get("/api/audit-log", headers=role_headers["viewer"])).status_code == 403
    assert (await client.get("/api/audit-log", headers=role_headers["member"])).status_code == 403
    resp = await client.get("/api/audit-log", headers=auth_headers)
    assert resp.status_code == 200
    assert all("user" in row for row in resp.json())


async def test_recent_queries_are_your_own(client, auth_headers, role_headers, two_questions) -> None:  # noqa: F811
    as_member = await client.get("/api/queries/recent?limit=50", headers=role_headers["member"])
    assert [r["details"]["query"] for r in as_member.json()] == ["member question"]
    as_admin = await client.get("/api/queries/recent?limit=50", headers=auth_headers)
    seen = {r["details"].get("query") for r in as_admin.json()}
    assert {"admin question", "member question"} <= seen


async def test_top_queries_hidden_from_non_admins(client, auth_headers, role_headers, two_questions) -> None:  # noqa: F811
    as_member = (await client.get("/api/analytics", headers=role_headers["member"])).json()
    assert "top_queries" not in as_member
    assert "total_queries" in as_member and "source_usage" in as_member
    as_admin = (await client.get("/api/analytics", headers=auth_headers)).json()
    assert any(q["query"] == "member question" for q in as_admin["top_queries"])


async def test_top_queries_flag_opens_it_to_everyone(client, role_headers, two_questions) -> None:  # noqa: F811
    privacy = client._transport.app.state.settings.privacy
    privacy.show_top_queries_to_all = True
    try:
        body = (await client.get("/api/analytics", headers=role_headers["member"])).json()
        assert "top_queries" in body
    finally:
        privacy.show_top_queries_to_all = False


# Non-admins may save their own notification preferences through PUT
# /api/settings; anything instance-wide (here: the app section) is refused.
ADMIN_ONLY = [
    ("GET", "/api/users", None),
    ("GET", "/api/invitations", None),
    ("GET", "/api/audit-log", None),
    ("GET", "/api/analytics/cost", None),
    ("GET", "/api/admin/quality/summary", None),
    ("GET", "/api/admin/quality/evaluations", None),
    ("GET", "/api/admin/quality/guardrail-events", None),
    ("PUT", "/api/settings", {"app": {"name": "Renamed"}}),
    ("POST", "/api/graph/communities/rebuild", {}),
]


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ONLY)
async def test_endpoints_about_other_users_require_admin(client, role_headers, method, path, body) -> None:  # noqa: F811
    for role in ("viewer", "member"):
        resp = await client.request(method, path, headers=role_headers[role], json=body)
        assert resp.status_code == 403, f"{method} {path} as {role}: {resp.status_code}"
    assert (await client.request(method, path, json=body)).status_code == 401
