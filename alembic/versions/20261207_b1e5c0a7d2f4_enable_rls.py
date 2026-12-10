"""Lock every table down for Supabase.

Supabase auto-exposes the `public` schema through its Data API (PostgREST) to the
`anon` and `authenticated` roles. Rawi never uses that API: all access goes through
FastAPI, which connects as the table owner (owners bypass RLS). Enabling RLS with no
policies, and revoking grants from those roles, means the Data API can read nothing.
On plain Postgres (local/dev/tests) the roles don't exist and only RLS is enabled.

Revision ID: b1e5c0a7d2f4
Revises: 46cf6132044c
Create Date: 2026-12-07
"""
from collections.abc import Sequence

from alembic import op

revision: str = "b1e5c0a7d2f4"
down_revision: str | None = "46cf6132044c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENABLE = """
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', r.tablename);
  END LOOP;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
    EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon';
    EXECUTE 'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon';
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon';
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
    EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM authenticated';
    EXECUTE 'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM authenticated';
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM authenticated';
  END IF;
END $$;
"""

DISABLE = """
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I DISABLE ROW LEVEL SECURITY', r.tablename);
  END LOOP;
END $$;
"""


def upgrade() -> None:
    op.execute(ENABLE)


def downgrade() -> None:
    op.execute(DISABLE)
