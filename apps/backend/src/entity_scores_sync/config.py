"""Static configuration of the administrator and manager sync: the two sheets that feed it
and the headers their columns are read from.

Columns are located by header text, never by position. Header matching ignores case, accents
and spacing, and any other column of the sheet is ignored.
"""

from __future__ import annotations

import os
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


@dataclass(frozen=True)
class EntityScoresSettings:
    """Settings of this sync on top of the Azure and site ones that
    `catalog_sync.config.Settings` already reads.

    It has no flag and no variable of its own: the sheets are in the same workbook the
    normalized catalog sync reads, so this sync runs when
    `SHAREPOINT_NORMALIZED_SYNC_ENABLED` is true and uses the same
    `SHAREPOINT_NORMALIZED_FILE_PATH`."""

    sync_enabled: bool
    file_path: str | None = None

    @classmethod
    def from_env(cls) -> EntityScoresSettings:
        enabled = os.environ.get("SHAREPOINT_NORMALIZED_SYNC_ENABLED", "false")
        return cls(
            sync_enabled=enabled.strip().lower() == "true",
            file_path=os.environ.get("SHAREPOINT_NORMALIZED_FILE_PATH"),
        )
