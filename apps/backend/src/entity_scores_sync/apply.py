"""Writes of the administrator and manager sync.

Both tables, the state and the issues change in one transaction, or not at all. The rows are
read inside it, under the same per table advisory locks the admin view takes and with the
rows locked, so a write from the app cannot slip between what the diff saw and what is
written.

Table names come from `db.entity_scores`, never from the workbook.
"""

from __future__ import annotations

import json

import asyncpg

from db.entity_scores import LOCK_KEYS, TABLES, normalize_slugs
from entity_scores_sync.config import SHEETS
from entity_scores_sync.diff import (
    DELETABLE_ORIGIN,
    ExistingEntity,
    KindChanges,
    diff_entities,
)
from entity_scores_sync.parser import SheetRow, WorkbookShapeError


async def load_entities(
    conn: asyncpg.Connection, table: str, *, for_update: bool = False
) -> list[ExistingEntity]:
    """Every row of `table`, deleted ones included."""
    lock = " FOR UPDATE" if for_update else ""
    rows = await conn.fetch(
        f"SELECT id, name, score, origin, deleted_at FROM {table} ORDER BY id{lock}"
    )
    return [
        ExistingEntity(
            id=row["id"],
            name=row["name"],
            score=row["score"],
            origin=row["origin"],
            deleted=row["deleted_at"] is not None,
        )
        for row in rows
    ]


async def _apply_changes(conn: asyncpg.Connection, table: str, changes: KindChanges) -> None:
    for restore in changes.restores:
        await conn.execute(
            f"UPDATE {table} SET deleted_at = NULL, updated_at = now() WHERE id = $1",
            restore.id,
        )
    for update in changes.updates:
        await conn.execute(
            f"UPDATE {table} SET score = $2, updated_at = now() WHERE id = $1",
            update.id,
            update.new,
        )
    for delete in changes.soft_deletes:
        # The origin is checked again here: no row the sync did not insert is ever deleted.
        await conn.execute(
            f"UPDATE {table} SET deleted_at = now(), updated_at = now() "
            "WHERE id = $1 AND origin = $2 AND deleted_at IS NULL",
            delete.id,
            DELETABLE_ORIGIN,
        )
    for insert in changes.inserts:
        await conn.execute(
            f"INSERT INTO {table} (name, score, slugs, origin, updated_at) "
            "VALUES ($1, $2, $3::jsonb, $4, now())",
            insert.name,
            insert.score,
            json.dumps(normalize_slugs(insert.name, [])),
            DELETABLE_ORIGIN,
        )


def summarize(changes: KindChanges) -> dict[str, int]:
    return {
        "inserted": len(changes.inserts),
        "updated": len(changes.updates),
        "restored": len(changes.restores),
        "deleted": len(changes.soft_deletes),
        "unchanged": changes.unchanged,
        "reported": len(changes.issues),
    }


async def _save_report(
    conn: asyncpg.Connection, content_hash: str, changes: dict[str, KindChanges]
) -> None:
    """Keep what the view shows: the run, its counts and the problems of this run only."""
    await conn.execute("DELETE FROM entity_score_sync_issue")
    for kind, kind_changes in changes.items():
        for issue in kind_changes.issues:
            await conn.execute(
                "INSERT INTO entity_score_sync_issue (kind, row_number, name, value, reason) "
                "VALUES ($1, $2, $3, $4, $5)",
                kind,
                issue.row_number,
                issue.name,
                issue.value,
                issue.reason,
            )
    await conn.execute(
        "INSERT INTO entity_score_sync_state "
        "(id, last_processed_hash, last_run_at, error_code, error_detail, summary) "
        "VALUES (1, $1, now(), NULL, NULL, $2::jsonb) "
        "ON CONFLICT (id) DO UPDATE SET last_processed_hash = EXCLUDED.last_processed_hash, "
        "last_run_at = EXCLUDED.last_run_at, error_code = NULL, error_detail = NULL, "
        "summary = EXCLUDED.summary",
        content_hash,
        json.dumps({kind: summarize(c) for kind, c in changes.items()}),
    )


async def apply_sheets(
    pool: asyncpg.Pool, sheets: dict[str, tuple[SheetRow, ...]], content_hash: str
) -> dict[str, KindChanges]:
    """Compare and write both tables in one transaction; returns what was done, by kind."""
    result: dict[str, KindChanges] = {}
    async with pool.acquire() as conn, conn.transaction():
        for key in sorted(LOCK_KEYS.values()):
            await conn.execute("SELECT pg_advisory_xact_lock($1)", key)
        for spec in SHEETS:
            table = TABLES[spec.kind]
            existing = await load_entities(conn, table, for_update=True)
            changes = diff_entities(existing, sheets[spec.kind])
            await _apply_changes(conn, table, changes)
            result[spec.kind] = changes
        await _save_report(conn, content_hash, result)
    return result


async def record_failure(pool: asyncpg.Pool, error: WorkbookShapeError) -> None:
    """Show why nothing was applied. The row problems of the previous run are dropped and
    its hash is cleared, so the next file is processed even when it equals the last good
    one and the error does not stay on screen."""
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("DELETE FROM entity_score_sync_issue")
        await conn.execute(
            "INSERT INTO entity_score_sync_state "
            "(id, last_processed_hash, last_run_at, error_code, error_detail, summary) "
            "VALUES (1, NULL, now(), $1, $2, '{}'::jsonb) "
            "ON CONFLICT (id) DO UPDATE SET last_processed_hash = NULL, "
            "last_run_at = EXCLUDED.last_run_at, error_code = EXCLUDED.error_code, "
            "error_detail = EXCLUDED.error_detail, summary = EXCLUDED.summary",
            error.code,
            error.detail,
        )
