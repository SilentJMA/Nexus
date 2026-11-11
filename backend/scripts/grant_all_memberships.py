"""Add every non-admin user to every project.

Run this once before turning on ``access.scope_by_project`` on an existing
installation: it reproduces today's "everyone reads everything" as explicit
memberships, which you can then trim project by project. Existing memberships
and their roles are left alone. Safe to run again.

    python -m scripts.grant_all_memberships            # apply
    python -m scripts.grant_all_memberships --dry-run  # show what would change
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

_MISSING = """
    SELECT u.id AS user_id, p.id AS project_id
    FROM users u CROSS JOIN projects p
    WHERE u.role <> 'admin'
      AND NOT EXISTS (
          SELECT 1 FROM project_members m WHERE m.user_id = u.id AND m.project_id = p.id
      )
"""


async def grant(database_url: str, *, dry_run: bool = False) -> dict[str, int]:
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as conn:
            users = (await conn.execute(text("SELECT count(*) FROM users WHERE role <> 'admin'"))).scalar_one()
            projects = (await conn.execute(text("SELECT count(*) FROM projects"))).scalar_one()
            missing = (await conn.execute(text(f"SELECT count(*) FROM ({_MISSING}) m"))).scalar_one()
            if not dry_run and missing:
                # Viewers get a read-only membership; members keep edit rights.
                await conn.execute(text(
                    "INSERT INTO project_members (user_id, project_id, role) "
                    "SELECT m.user_id, m.project_id, "
                    "       (CASE WHEN u.role = 'viewer' THEN 'viewer' ELSE 'member' END)::project_member_role "
                    f"FROM ({_MISSING}) m JOIN users u ON u.id = m.user_id "
                    "ON CONFLICT DO NOTHING"
                ))
    finally:
        await engine.dispose()
    return {"users": int(users), "projects": int(projects), "added": int(missing)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="report without changing anything")
    args = parser.parse_args()

    from app.config import load_settings

    result = asyncio.run(grant(load_settings().database.url, dry_run=args.dry_run))
    verb = "Would add" if args.dry_run else "Added"
    print(
        f"{verb} {result['added']} membership(s): {result['users']} non-admin user(s) "
        f"x {result['projects']} project(s). Admins already read every project."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
