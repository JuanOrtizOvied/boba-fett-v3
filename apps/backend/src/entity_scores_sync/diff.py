"""Diff engine of the administrator and manager sync: the rows of one table + the rows of its
sheet -> what to insert, update, restore and soft delete, and what to report.

Pure module: no network, no database.

Rows are matched by name only, ignoring case, accents and extra spaces; the alternative names
of a row never count. The sheet has the last word on the score. An existing row keeps its
database name, and only its score changes.

Only a row the sync inserted (`origin = 'excel'`) is ever soft deleted, and only when its
name is no longer in the sheet. A named row with any problem still counts as present, and a
sheet without a single named row deletes nothing.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from db.entity_scores import MAX_NAME, clean_name, fold
from entity_scores_sync.parser import SheetRow

# The only origin the sync may delete. Written as what is allowed, not as what is excluded,
# so a new origin is protected from the start.
DELETABLE_ORIGIN = "excel"

# Why a row was not applied (or, for `duplicate_same`, was applied only once).
INVALID_SCORE = "invalid_score"
MISSING_SCORE = "missing_score"
DUPLICATE_CONFLICT = "duplicate_conflict"
DUPLICATE_SAME = "duplicate_same"
AMBIGUOUS_NAME = "ambiguous_name"
NAME_TOO_LONG = "name_too_long"

_MAX_VALUE = 200


@dataclass(frozen=True)
class ExistingEntity:
    """A row of `administrator` or `manager` as the diff needs it."""

    id: int
    name: str
    score: int | None
    origin: str
    deleted: bool = False


@dataclass(frozen=True)
class Insert:
    name: str
    score: int


@dataclass(frozen=True)
class ScoreUpdate:
    id: int
    name: str
    old: int | None
    new: int


@dataclass(frozen=True)
class Restore:
    id: int
    name: str


@dataclass(frozen=True)
class SoftDelete:
    id: int
    name: str


@dataclass(frozen=True)
class Issue:
    """A problem of one sheet row, as the admin view shows it. `value` is the score cell."""

    row_number: int
    name: str
    value: str
    reason: str


@dataclass(frozen=True)
class KindChanges:
    inserts: tuple[Insert, ...] = ()
    updates: tuple[ScoreUpdate, ...] = ()
    restores: tuple[Restore, ...] = ()
    soft_deletes: tuple[SoftDelete, ...] = ()
    issues: tuple[Issue, ...] = ()
    unchanged: int = 0


def is_empty(cell: Any) -> bool:
    return cell is None or (isinstance(cell, str) and not cell.strip())


def valid_score(cell: Any) -> int | None:
    """The score of a numeric cell holding a whole number from 1 to 10, else None. Text is
    never converted."""
    if isinstance(cell, bool) or not isinstance(cell, (int, float)):
        return None
    if not 1 <= cell <= 10 or cell != int(cell):
        return None
    return int(cell)


def _value_text(cell: Any) -> str:
    if is_empty(cell):
        return ""
    if isinstance(cell, float) and cell.is_integer():
        cell = int(cell)
    return str(cell)[:_MAX_VALUE]


def _cell_key(cell: Any) -> Any:
    """What makes two score cells of a repeated name equal: 7 and 7.0 are the same."""
    if is_empty(cell):
        return None
    score = valid_score(cell)
    return score if score is not None else ("invalid", _value_text(cell))


def _issue(row: SheetRow, reason: str) -> Issue:
    return Issue(row.row_number, row.name[:MAX_NAME], _value_text(row.score), reason)


def diff_entities(existing: Iterable[ExistingEntity], rows: Iterable[SheetRow]) -> KindChanges:
    """What applying `rows` to `existing` (deleted rows included) would do."""
    existing = list(existing)
    by_key: dict[str, list[ExistingEntity]] = {}
    for entity in existing:
        by_key.setdefault(fold(entity.name), []).append(entity)

    groups: dict[str, list[SheetRow]] = {}
    for row in rows:
        groups.setdefault(fold(row.name), []).append(row)

    inserts: list[Insert] = []
    updates: list[ScoreUpdate] = []
    restores: list[Restore] = []
    issues: list[Issue] = []
    unchanged = 0

    for key, group in groups.items():
        first = group[0]
        if len(first.name) > MAX_NAME:
            issues.extend(_issue(row, NAME_TOO_LONG) for row in group)
            continue
        if len(group) > 1:
            if len({_cell_key(row.score) for row in group}) > 1:
                issues.extend(_issue(row, DUPLICATE_CONFLICT) for row in group)
                continue
            issues.extend(_issue(row, DUPLICATE_SAME) for row in group)

        matches = by_key.get(key, [])
        exact = [e for e in matches if clean_name(e.name) == first.name]
        candidates = exact or matches
        if len(candidates) > 1:
            issues.append(_issue(first, AMBIGUOUS_NAME))
            continue

        score = valid_score(first.score)
        if not candidates:
            if score is not None:
                inserts.append(Insert(first.name, score))
            else:
                reason = MISSING_SCORE if is_empty(first.score) else INVALID_SCORE
                issues.append(_issue(first, reason))
            continue

        entity = candidates[0]
        changed = False
        if entity.deleted:
            restores.append(Restore(entity.id, entity.name))
            changed = True
        if score is None:
            if not is_empty(first.score):
                issues.append(_issue(first, INVALID_SCORE))
        elif score != entity.score:
            updates.append(ScoreUpdate(entity.id, entity.name, entity.score, score))
            changed = True
        if not changed:
            unchanged += 1

    soft_deletes: list[SoftDelete] = []
    if groups:
        soft_deletes = [
            SoftDelete(e.id, e.name)
            for e in existing
            if e.origin == DELETABLE_ORIGIN and not e.deleted and fold(e.name) not in groups
        ]

    return KindChanges(
        inserts=tuple(inserts),
        updates=tuple(updates),
        restores=tuple(restores),
        soft_deletes=tuple(soft_deletes),
        issues=tuple(sorted(issues, key=lambda issue: issue.row_number)),
        unchanged=unchanged,
    )
