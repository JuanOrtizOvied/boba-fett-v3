"""Static configuration of the administrator and manager sync: the two sheets that feed it
and the headers their columns are read from.

Columns are located by header text, never by position. Header matching ignores case, accents
and spacing, and any other column of the sheet is ignored.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SheetSpec:
    """One sheet and the table it feeds. `kind` is the name the admin view uses."""

    kind: str
    sheet: str
    name_header: str
    score_header: str = "SCORE"


SHEETS = (
    SheetSpec(kind="administrators", sheet="Administrador", name_header="RIESGO ADMINISTRADOR"),
    SheetSpec(kind="managers", sheet="Gestor", name_header="RIESGO GESTOR"),
)
