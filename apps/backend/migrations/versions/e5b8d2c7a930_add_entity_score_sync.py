"""add_entity_score_sync

Revision ID: e5b8d2c7a930
Revises: c9a4e6d2f815
Create Date: 2026-11-30 00:00:00.000000

Prepares `administrator` and `manager` for the sync with the SharePoint workbook:

- `origin` on both tables says who created a row: `initial` (the rows that were already there),
  `app` (the admin view) or `excel` (the sync). The sync only ever deletes `excel` rows. The
  default is the protected value `initial`, so a writer that does not say where a row comes from
  never creates one the sync can delete, and the existing rows need no backfill.
- `entity_score_sync_state`: one row with the hash of the last applied workbook, when it ran,
  the error that stopped it (a missing sheet or header) and the counts.
- `entity_score_sync_issue`: the rows of the sheets the last run could not apply.

The statements mirror `src/db/schema.sql` and are idempotent, because a deployed backend
runs `alembic upgrade head`, not `schema.sql`.
"""

from alembic import op

revision = "e5b8d2c7a930"
down_revision = "c9a4e6d2f815"
branch_labels = None
depends_on = None

_TABLES = ("administrator", "manager")


def upgrade() -> None:
    for table in _TABLES:
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL "
            f"DEFAULT 'initial' CONSTRAINT {table}_origin_check "
            "CHECK (origin IN ('initial', 'app', 'excel'))"
        )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS entity_score_sync_state (
            id INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            last_processed_hash TEXT,
            last_run_at TIMESTAMPTZ,
            error_code TEXT,
            error_detail TEXT,
            summary JSONB NOT NULL DEFAULT '{}'::jsonb
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS entity_score_sync_issue (
            id SERIAL PRIMARY KEY,
            kind TEXT NOT NULL CHECK (kind IN ('administrators', 'managers')),
            row_number INTEGER NOT NULL,
            name TEXT NOT NULL,
            value TEXT NOT NULL DEFAULT '',
            reason TEXT NOT NULL
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS entity_score_sync_issue")
    op.execute("DROP TABLE IF EXISTS entity_score_sync_state")
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS origin")
