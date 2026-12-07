"""Excel workbook parser of the administrator and manager sync: bytes -> the named rows of
each sheet.

Pure module: no network, no database. It does not judge a score: the cell is handed over as
it is and the diff decides, because the same bad value means something different for a new
name and for one already stored.

Both sheets and their headers are checked before any row is read. A missing one raises: the
file is not the workbook this sync understands and nothing must be applied to either table.
A row without a name is ignored, whatever its other cells hold. Formulas are read by their
cached value.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Any

from openpyxl import load_workbook

from db.entity_scores import clean_name, fold
from entity_scores_sync.config import SHEETS, SheetSpec

_ZERO_WIDTH = re.compile("[​‌‍﻿]")


class WorkbookShapeError(ValueError):
    """The workbook lacks something the sync needs. `code` and `detail` are what the admin
    view shows; neither holds a cell value."""

    code = "bad_workbook"

    def __init__(self, detail: str) -> None:
        super().__init__(f"{self.code}: {detail}")
        self.detail = detail


class MissingSheetError(WorkbookShapeError):
    code = "missing_sheet"


class MissingColumnError(WorkbookShapeError):
    code = "missing_header"


@dataclass(frozen=True)
class SheetRow:
    """A row with a name. `name` has no extra spaces and keeps its capitals and accents;
    `score` is the cell as read."""

    row_number: int
    name: str
    score: Any = None


def _name(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return clean_name(_ZERO_WIDTH.sub("", str(value)))


def _positions(header_row: tuple, spec: SheetSpec) -> tuple[int, int]:
    """The 0-based positions of the name and score columns."""
    lookup: dict[str, int] = {}
    for position, cell in enumerate(header_row):
        if cell not in (None, ""):
            lookup.setdefault(fold(str(cell)), position)
    missing = [h for h in (spec.name_header, spec.score_header) if fold(h) not in lookup]
    if missing:
        raise MissingColumnError(f"{spec.sheet}: {', '.join(missing)}")
    return lookup[fold(spec.name_header)], lookup[fold(spec.score_header)]


def parse_workbook(data: bytes) -> dict[str, tuple[SheetRow, ...]]:
    """The named rows of both sheets of `data` (an `.xlsx` file's bytes), by kind."""
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        missing = [spec.sheet for spec in SHEETS if spec.sheet not in workbook.sheetnames]
        if missing:
            raise MissingSheetError(", ".join(missing))

        positions: dict[str, tuple[int, int]] = {}
        for spec in SHEETS:
            header = next(workbook[spec.sheet].iter_rows(max_row=1, values_only=True), ())
            positions[spec.kind] = _positions(header, spec)

        result: dict[str, tuple[SheetRow, ...]] = {}
        for spec in SHEETS:
            name_at, score_at = positions[spec.kind]
            rows: list[SheetRow] = []
            cells = workbook[spec.sheet].iter_rows(min_row=2, values_only=True)
            for row_number, row in enumerate(cells, start=2):
                name = _name(row[name_at]) if name_at < len(row) else ""
                if not name:
                    continue
                score = row[score_at] if score_at < len(row) else None
                rows.append(SheetRow(row_number, name, score))
            result[spec.kind] = tuple(rows)
    finally:
        workbook.close()
    return result
