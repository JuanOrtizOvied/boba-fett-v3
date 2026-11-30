"""One run of the administrator and manager sync: lock, hash, parse, diff, apply.

`run_sync_from_bytes` is what the local command uses (always `force=True`).
`run_sync_from_sharepoint` downloads the workbook inside the lock and runs the same pass
with `force=False`, so unchanged content is a no-op. The hash is stored only after the
changes were applied, so a failed run is retried by the next trigger.

Logs carry counts, sheet row numbers and error types, never a name or a cell value.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field

import asyncpg

from catalog_sync.config import Settings
from catalog_sync.graph import GraphClient, GraphConfigError, GraphError
from catalog_sync.lock import advisory_lock
from db.entity_scores import TABLES
from entity_scores_sync.apply import apply_sheets, load_entities, record_failure, summarize
from entity_scores_sync.config import SHEETS, EntityScoresSettings
from entity_scores_sync.diff import KindChanges, diff_entities
from entity_scores_sync.parser import WorkbookShapeError, parse_workbook

# Distinct from the keys of `catalog_sync.lock` (..001, ..002), of the normalized catalog
# sync (..003), of the properties sync (..004), of the entity writes (..010, ..011) and of
# the Markowitz matrix (..020): advisory lock keys share one namespace per database.
ENTITY_SCORES_SYNC_LOCK_KEY = 8_401_002_005

logger = logging.getLogger(__name__)


class SyncDisabledError(RuntimeError):
    """The sync was asked to run while `SHAREPOINT_NORMALIZED_SYNC_ENABLED` is false (this
    sync rides on it), so no Graph call is made."""


@dataclass(frozen=True)
class RunReport:
    content_hash: str
    skipped: bool
    changes: dict[str, KindChanges] = field(default_factory=dict)


def describe_error(exc: BaseException) -> str:
    """An error as a log-safe text. Never the message of a database error, which may hold
    row values."""
    if isinstance(exc, GraphError):
        return f"{type(exc).__name__} (status {exc.status}, code {exc.code})"
    if isinstance(exc, WorkbookShapeError):
        # Sheet and header names only, never a cell.
        return str(exc)
    return type(exc).__name__


async def preview(pool: asyncpg.Pool, data: bytes) -> dict[str, KindChanges]:
    """What a run over `data` would change, by kind. Reads only."""
    sheets = parse_workbook(data)
    async with pool.acquire() as conn:
        return {
            spec.kind: diff_entities(
                await load_entities(conn, TABLES[spec.kind]), sheets[spec.kind]
            )
            for spec in SHEETS
        }


async def _run_locked(pool: asyncpg.Pool, data: bytes, *, force: bool) -> RunReport:
    """One pass over `data`. The caller MUST hold the advisory lock."""
    content_hash = hashlib.sha256(data).hexdigest()
    if not force:
        last = await pool.fetchval(
            "SELECT last_processed_hash FROM entity_score_sync_state WHERE id = 1"
        )
        if last == content_hash:
            return RunReport(content_hash=content_hash, skipped=True)

    try:
        sheets = parse_workbook(data)
    except WorkbookShapeError as exc:
        await record_failure(pool, exc)
        raise
    changes = await apply_sheets(pool, sheets, content_hash)
    for kind, kind_changes in changes.items():
        counts = summarize(kind_changes)
        logger.info(
            "Entity scores sync, %s: %s",
            kind,
            ", ".join(f"{name}={count}" for name, count in counts.items()),
        )
        if kind_changes.issues:
            logger.warning(
                "Entity scores sync, %s: sheet rows reported: %s",
                kind,
                ", ".join(str(issue.row_number) for issue in kind_changes.issues),
            )
    return RunReport(content_hash=content_hash, skipped=False, changes=changes)


async def run_sync_from_bytes(pool: asyncpg.Pool, data: bytes, *, force: bool = False) -> RunReport:
    """Run one sync pass over `data` (an `.xlsx` file's bytes). Unless `force`, content
    equal to the last applied one is skipped without parsing."""
    async with advisory_lock(pool, ENTITY_SCORES_SYNC_LOCK_KEY):
        return await _run_locked(pool, data, force=force)


def _require_settings(settings: Settings, scores: EntityScoresSettings) -> tuple[str, str]:
    missing = [
        name
        for name, value in (
            ("SHAREPOINT_SITE_ID", settings.sharepoint_site_id),
            ("SHAREPOINT_NORMALIZED_FILE_PATH", scores.file_path),
        )
        if not value
    ]
    if missing:
        raise GraphConfigError(f"Missing SharePoint settings: {', '.join(missing)}")
    assert settings.sharepoint_site_id and scores.file_path
    return settings.sharepoint_site_id, scores.file_path


async def download_workbook(
    *,
    settings: Settings | None = None,
    scores: EntityScoresSettings | None = None,
    client: GraphClient | None = None,
) -> bytes:
    """Download the configured workbook straight from its path. Ignores the enabled flag:
    it is an explicit action."""
    settings = settings or Settings.from_env()
    scores = scores or EntityScoresSettings.from_env()
    site_id, file_path = _require_settings(settings, scores)
    if client is not None:
        return await client.download_file(site_id, file_path)
    async with GraphClient(settings) as graph:
        return await graph.download_file(site_id, file_path)


async def run_sync_from_sharepoint(
    pool: asyncpg.Pool,
    *,
    settings: Settings | None = None,
    scores: EntityScoresSettings | None = None,
    client: GraphClient | None = None,
    force: bool = False,
) -> RunReport:
    """Download the workbook from SharePoint and run one sync pass over it.

    The file is fetched inside the advisory lock: two notifications that arrive together run
    one after the other, and the second one downloads the latest version, so an older
    download never overwrites a newer one.

    Raises `SyncDisabledError` when the normalized sync is disabled and `GraphConfigError`
    when the site or the file path are not configured, both before any Graph call."""
    settings = settings or Settings.from_env()
    scores = scores or EntityScoresSettings.from_env()
    if not scores.sync_enabled:
        raise SyncDisabledError("SHAREPOINT_NORMALIZED_SYNC_ENABLED is false")
    _require_settings(settings, scores)

    owns_client = client is None
    graph = client or GraphClient(settings)
    try:
        async with advisory_lock(pool, ENTITY_SCORES_SYNC_LOCK_KEY):
            data = await download_workbook(settings=settings, scores=scores, client=graph)
            return await _run_locked(pool, data, force=force)
    finally:
        if owns_client:
            await graph.aclose()
