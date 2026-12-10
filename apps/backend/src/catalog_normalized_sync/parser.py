"""Excel workbook parser for the normalized catalog: bytes -> typed rows of
the three sheets, keyed by DB field name.

Pure module: no network, no database. A row that cannot be trusted (blank
key, blank required value, a number that is not a number, a repeated key) is
skipped and reported instead of raising, so one bad row never blocks the
rest. A missing sheet or a missing required column does raise: the file is
not the workbook this sync understands and nothing should be applied.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from openpyxl import load_workbook

from catalog_normalized_sync.config import SHEETS, Column, SheetSpec
from catalog_sync.normalize import normalize_key
from db.seed_catalog import _clean, _parse_pct_list


class MissingSheetError(ValueError):
    """A sheet this sync needs is not in the workbook."""


class MissingColumnError(ValueError):
    """A required column is not in the header row of its sheet."""


KIND_NON_NUMERIC = "non_numeric"
KIND_BLANK_REQUIRED = "blank_required"
KIND_DUPLICATE_KEY = "duplicate_key"
KIND_NON_INTEGER = "non_integer"
KIND_INVALID_VALUE = "invalid_value"
KIND_INVALID_DATE = "invalid_date"
KIND_OUT_OF_RANGE = "out_of_range"

# How much of the offending cell is kept in a report.
_SHOWN_VALUE_LIMIT = 80


@dataclass(frozen=True)
class CellProblem:
    """One bad cell of a skipped row: what is wrong (`kind`), where (`column` is the
    header of the sheet and `field` the DB field, both empty for a repeated key) and
    the text found there, cut to a short length."""

    kind: str
    column: str
    field: str
    value: str = ""

    @property
    def message(self) -> str:
        """The reason as text, as the report has always worded it."""
        if self.kind == KIND_NON_NUMERIC:
            return f"non-numeric value in {self.column!r}"
        if self.kind == KIND_BLANK_REQUIRED:
            return f"blank {self.column!r}"
        if self.kind == KIND_NON_INTEGER:
            return f"not a whole number in {self.column!r}"
        if self.kind == KIND_INVALID_VALUE:
            return f"unexpected value in {self.column!r}"
        if self.kind == KIND_INVALID_DATE:
            return f"not a date in {self.column!r}"
        if self.kind == KIND_OUT_OF_RANGE:
            return f"value out of range in {self.column!r}"
        return "duplicate key"


def _shown(raw: object) -> str:
    """The cell as short text for a report."""
    return str(raw).strip()[:_SHOWN_VALUE_LIMIT] if raw is not None else ""


class _InvalidRowError(ValueError):
    """The row is skipped. `problems` lists every bad cell of it; the message is the
    text of the first one, which is the reason shown in the report."""

    def __init__(self, problems: tuple[CellProblem, ...]) -> None:
        self.problems = problems
        super().__init__(problems[0].message)


class _BadCellError(ValueError):
    """A cell the column cannot hold. `kind` is the `CellProblem` kind it becomes."""

    kind = ""


class _NonNumericError(_BadCellError):
    """A number column holds text that is not a number."""

    kind = KIND_NON_NUMERIC


class _NonIntegerError(_BadCellError):
    """A whole-number column holds a number with decimals."""

    kind = KIND_NON_INTEGER


class _InvalidValueError(_BadCellError):
    """A yes/no column holds a text that means neither."""

    kind = KIND_INVALID_VALUE


class _InvalidDateError(_BadCellError):
    """A date column holds something that is not a date cell."""

    kind = KIND_INVALID_DATE


class _OutOfRangeError(_BadCellError):
    """A number is outside the bounds of its column."""

    kind = KIND_OUT_OF_RANGE


@dataclass(frozen=True)
class ParsedRow:
    """One data row. `key` is the tuple of the sheet's key fields and
    `values` holds every synced column present in the sheet (keys included):
    text as `str` (`str | None` for `optional_text`), numbers as `float | None`, whole
    numbers as `int | None`, yes/no values as `bool | None`, dates as `date | None`,
    percentage lists as a tuple of `(name, percentage)`."""

    row_number: int
    key: tuple[str, ...]
    values: dict[str, Any]


@dataclass(frozen=True)
class SkippedRow:
    """`key` is the row's business key when it could be read. The diff counts
    such a row as still in the workbook, so a row that only has a bad value
    never gets its database row soft-deleted. `reason` is the text of the first
    problem; `problems` lists every bad cell of the row, so whoever fixes the
    workbook is told all of them at once."""

    sheet: str
    row_number: int
    reason: str
    key: tuple[str, ...] | None = None
    problems: tuple[CellProblem, ...] = ()


@dataclass(frozen=True)
class ParsedWorkbook:
    products: tuple[ParsedRow, ...]
    series: tuple[ParsedRow, ...]
    admins: tuple[ParsedRow, ...]
    skipped: tuple[SkippedRow, ...]


def _text(value: object) -> str:
    """Cell as trimmed text; a whole float drops the trailing `.0`."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return _clean(value)


def _number(value: object) -> float | None:
    """Blank is `None`. Text that is not a plain number (for example `3.84%`)
    is rejected instead of guessed: the DB stores fractions."""
    if isinstance(value, bool):
        raise ValueError("boolean")
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = _clean(value)
    if not text:
        return None
    return float(text.replace(",", "."))


def _allocations(value: object, *, fallback_100: bool) -> tuple[tuple[str, float], ...]:
    items = json.loads(_parse_pct_list(_text(value), fallback_100=fallback_100))
    return tuple((item["name"], float(item["percentage"])) for item in items)


def _check_range(column: Column, number: float) -> None:
    """Raise when `number` is outside the bounds of `column`. Written as a negated
    comparison so that NaN, which compares false with everything, is rejected too."""
    if column.min_value is not None and not number >= column.min_value:
        raise _OutOfRangeError
    if column.max_value is not None and not number <= column.max_value:
        raise _OutOfRangeError


def _is_blank_text(column: Column, raw: object) -> bool:
    """True for a text the workbook allows in this column as "no value"."""
    return (
        isinstance(raw, str)
        and bool(column.blank_texts)
        and normalize_key(raw) in {normalize_key(text) for text in column.blank_texts}
    )


def _bounded_number(column: Column, raw: object) -> float | None:
    if _is_blank_text(column, raw):
        return None
    try:
        number = _number(raw)
    except ValueError:
        raise _NonNumericError from None
    if number is not None:
        _check_range(column, number)
    return number


def _whole_number(column: Column, raw: object) -> int | None:
    number = _bounded_number(column, raw)
    if number is None:
        return None
    if not number.is_integer():
        raise _NonIntegerError
    return int(number)


def _yes_no(column: Column, raw: object) -> bool | None:
    text = _text(raw)
    if not text:
        return None
    key = normalize_key(text)
    if key in {normalize_key(value) for value in column.true_values}:
        return True
    if key in {normalize_key(value) for value in column.false_values}:
        return False
    raise _InvalidValueError


def _date(raw: object) -> date | None:
    """Only a real date cell counts. Text that looks like a date is not guessed: the
    workbook shows dates as `dd-mm-yyyy` and as `mm-dd-yy`, so a text is ambiguous."""
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    raise _InvalidDateError


def _convert(column: Column, raw: object) -> Any:
    if column.type == "number":
        return _bounded_number(column, raw)
    if column.type == "integer":
        return _whole_number(column, raw)
    if column.type == "boolean":
        return _yes_no(column, raw)
    if column.type == "date":
        return _date(raw)
    if column.type == "optional_text":
        return _text(raw) or None
    if column.type == "allocations":
        return _allocations(raw, fallback_100=column.fallback_100)
    return _text(raw)


def _header_index(header_row: tuple, spec: SheetSpec) -> dict[str, int]:
    """DB field -> 0-based column position, matching headers by their
    normalized text (case, accents and spacing do not matter)."""
    lookup: dict[str, int] = {}
    for position, cell in enumerate(header_row):
        if cell not in (None, ""):
            lookup.setdefault(normalize_key(str(cell)), position)

    index: dict[str, int] = {}
    missing: list[str] = []
    for column in spec.columns:
        position = next(
            (lookup[key] for key in map(normalize_key, column.headers) if key in lookup), None
        )
        if position is not None:
            index[column.field] = position
        elif column.required:
            missing.append(column.headers[0])
    if missing:
        raise MissingColumnError(f"Sheet {spec.sheet_name!r} has no column: {', '.join(missing)}")
    return index


def _row_is_blank(row: tuple) -> bool:
    return all(cell is None or str(cell).strip() == "" for cell in row)


def _row_values(row: tuple, spec: SheetSpec, index: dict[str, int]) -> dict[str, Any]:
    """The typed values of a row. Every column is checked, not only until the first
    failure: if any cell is bad the row is rejected with ALL its problems."""
    values: dict[str, Any] = {}
    problems: list[CellProblem] = []
    for column in spec.columns:
        position = index.get(column.field)
        if position is None:
            continue
        raw = row[position] if position < len(row) else None
        header = column.headers[0]
        try:
            value = _convert(column, raw)
        except _BadCellError as exc:
            problems.append(CellProblem(exc.kind, header, column.field, _shown(raw)))
            continue
        if column.required and not column.allow_blank and not value:
            problems.append(CellProblem(KIND_BLANK_REQUIRED, header, column.field))
            continue
        values[column.field] = value
    if problems:
        raise _InvalidRowError(tuple(problems))
    return values


def _raw_key(row: tuple, spec: SheetSpec, index: dict[str, int]) -> tuple[str, ...] | None:
    """The business key of a row that failed validation, or None when a key
    cell is missing or blank (and may not be)."""
    columns = {column.field: column for column in spec.columns}
    parts: list[str] = []
    for field in spec.key_fields:
        position = index.get(field)
        if position is None:
            return None
        value = _text(row[position]) if position < len(row) else ""
        if not value and not columns[field].allow_blank:
            return None
        parts.append(value)
    return tuple(parts)


def _parse_sheet(workbook: Any, spec: SheetSpec) -> tuple[list[ParsedRow], list[SkippedRow]]:
    if spec.sheet_name not in workbook.sheetnames:
        raise MissingSheetError(
            f"Sheet {spec.sheet_name!r} not found in workbook (available: {workbook.sheetnames!r})"
        )
    rows = workbook[spec.sheet_name].iter_rows(min_row=1, values_only=True)
    header = next(rows, None)
    if header is None:
        return [], []
    index = _header_index(header, spec)

    parsed: list[ParsedRow] = []
    skipped: list[SkippedRow] = []
    seen: set[tuple[str, ...]] = set()
    for row_number, row in enumerate(rows, start=2):
        if _row_is_blank(row):
            continue
        try:
            values = _row_values(row, spec, index)
        except _InvalidRowError as exc:
            skipped.append(
                SkippedRow(
                    spec.sheet_name, row_number, str(exc), _raw_key(row, spec, index), exc.problems
                )
            )
            continue
        key = tuple(values[field] for field in spec.key_fields)
        if key in seen:
            duplicate = CellProblem(KIND_DUPLICATE_KEY, "", "", _shown("|".join(key)))
            skipped.append(
                SkippedRow(spec.sheet_name, row_number, duplicate.message, key, (duplicate,))
            )
            continue
        seen.add(key)
        parsed.append(ParsedRow(row_number, key, values))
    return parsed, skipped


def parse_workbook(data: bytes) -> ParsedWorkbook:
    """Parse `data` (an `.xlsx` file's bytes) into the three sheets' rows."""
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        results = [_parse_sheet(workbook, spec) for spec in SHEETS]
    finally:
        workbook.close()
    (products, skipped_p), (series, skipped_s), (admins, skipped_a) = results
    return ParsedWorkbook(
        products=tuple(products),
        series=tuple(series),
        admins=tuple(admins),
        skipped=tuple(skipped_p + skipped_s + skipped_a),
    )
