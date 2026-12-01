"""Run the administrator and manager sync by hand, from a local file or from SharePoint.

    python -m entity_scores_sync.local path/to/workbook.xlsx
    python -m entity_scores_sync.local --sharepoint
    python -m entity_scores_sync.local --sharepoint --apply

Without `--apply` it only previews: it compares the workbook with the database inside a
read only transaction and prints what would change. Nothing is written and no migration
runs. With `--apply` it runs pending migrations, forces one pass and writes the changes.

`--sharepoint` downloads the workbook from the configured path (`SHAREPOINT_SITE_ID`,
`SHAREPOINT_NORMALIZED_FILE_PATH` and the Azure settings). It is an explicit manual action,
so it works whatever `SHAREPOINT_NORMALIZED_SYNC_ENABLED` says. Run it from `apps/backend`.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

import asyncpg

from catalog_sync.graph import GraphConfigError, GraphError
from db.connection import close_pool, get_pool
from db.entity_scores import TABLES
from entity_scores_sync.apply import load_entities, summarize
from entity_scores_sync.config import SHEETS
from entity_scores_sync.diff import KindChanges, diff_entities
from entity_scores_sync.parser import WorkbookShapeError, parse_workbook
from entity_scores_sync.service import download_workbook, run_sync_from_bytes

_DEFAULT_URL = "postgresql://postgres:postgres@localhost:5432/sabbi"


async def _preview_read_only(data: bytes) -> dict[str, KindChanges]:
    """The preview over a connection of its own: `get_pool` would run migrations."""
    sheets = parse_workbook(data)
    conn = await asyncpg.connect(os.environ.get("DATABASE_URL", _DEFAULT_URL))
    try:
        async with conn.transaction(readonly=True):
            return {
                spec.kind: diff_entities(
                    await load_entities(conn, TABLES[spec.kind]), sheets[spec.kind]
                )
                for spec in SHEETS
            }
    finally:
        await conn.close()


async def _apply(data: bytes) -> dict[str, KindChanges]:
    pool = await get_pool()
    try:
        return (await run_sync_from_bytes(pool, data, force=True)).changes
    finally:
        await close_pool()


def _print_changes(kind: str, changes: KindChanges, limit: int) -> None:
    counts = ", ".join(f"{count} {name}" for name, count in summarize(changes).items())
    print(f"\n{kind}: {counts}")
    lines = [
        *(f"  + {i.name} ({i.score})" for i in changes.inserts),
        *(f"  ~ {u.name}: {u.old} -> {u.new}" for u in changes.updates),
        *(f"  ^ {r.name} (restored)" for r in changes.restores),
        *(f"  - {d.name}" for d in changes.soft_deletes),
    ]
    for line in lines[:limit]:
        print(line)
    if len(lines) > limit:
        print(f"  ... {len(lines) - limit} more not shown (use --limit)")
    for issue in changes.issues:
        value = f" [{issue.value}]" if issue.value else ""
        print(f"  ! sheet row {issue.row_number}: {issue.name}{value}: {issue.reason}")


async def _run(args: argparse.Namespace) -> None:
    data = await download_workbook() if args.sharepoint else args.file.read_bytes()
    changes = await (_apply(data) if args.apply else _preview_read_only(data))
    for kind, kind_changes in changes.items():
        _print_changes(kind, kind_changes, args.limit)
    print("\nApplied." if args.apply else "\n[dry-run] Nothing was written.")


def main(argv: list[str] | None = None) -> int:
    from dotenv import load_dotenv

    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Run the administrator and manager sync by hand (preview unless --apply)."
    )
    parser.add_argument("file", nargs="?", type=Path, help="Path to a local .xlsx file")
    parser.add_argument(
        "--sharepoint", action="store_true", help="download the workbook from SharePoint"
    )
    parser.add_argument("--apply", action="store_true", help="write the changes to the database")
    parser.add_argument(
        "--limit", type=int, default=25, help="changes listed per table (default 25)"
    )
    args = parser.parse_args(argv)

    if args.sharepoint == (args.file is not None):
        parser.error("pass either a file or --sharepoint")
    if args.file is not None and not args.file.exists():
        print(f"File not found: {args.file}", file=sys.stderr)
        return 1

    try:
        asyncio.run(_run(args))
    except GraphConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except GraphError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except WorkbookShapeError as exc:
        print(f"Workbook error: {exc}", file=sys.stderr)
        return 1
    except asyncpg.UndefinedColumnError:
        print(
            "The database does not have the migration of this sync yet (start the API once).",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
