"""Static configuration for the normalized catalog sync: the three sheets of
the workbook, the Excel header each column is read from, and the
environment-driven settings.

Columns are located by header text, never by position, so they may move as
the sheet grows. A header that is not listed here is ignored (the key
columns `Llave (...)`, the repeated `Nombre de Producto` and the counters
`N° de series` / `N° de tenencias` are derived data, not synced).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

SHEET_PRODUCTS = "1. Productos"
SHEET_SERIES = "2. Producto x Serie"
SHEET_ADMINS = "3. Producto x Administrador"

LEVEL_PRODUCT = "product"
LEVEL_SERIES = "series"
LEVEL_ADMIN = "admin"

ColumnType = Literal["text", "optional_text", "number", "integer", "boolean", "date", "allocations"]


@dataclass(frozen=True)
class Column:
    """One synced column. `required` means the header must exist and the
    value must not be blank (a row that breaks it is skipped, not synced).
    `allow_blank` keeps the header requirement but lets the value be blank:
    the row is synced with an empty value so the observations can flag it,
    instead of dropping it and hiding the gap from the owners.

    `optional_text` is a text column that stores NULL, not an empty string, for
    a blank cell (the DB column is nullable TEXT with no default).
    `min_value` / `max_value` bound a `number` or `integer` column (a blank
    cell is not checked). `blank_texts` lists texts of a `number` or `integer`
    column that the workbook allows and that mean "no value": they are read as a
    blank cell (compared ignoring case, accents and spaces). A `boolean` column
    lists the texts that mean true and
    false (compared ignoring case, accents and spaces); a blank cell is None and
    any other text is a bad cell."""

    field: str
    headers: tuple[str, ...]
    type: ColumnType
    required: bool = False
    allow_blank: bool = False
    fallback_100: bool = False
    min_value: float | None = None
    max_value: float | None = None
    true_values: tuple[str, ...] = ()
    false_values: tuple[str, ...] = ()
    blank_texts: tuple[str, ...] = ()


@dataclass(frozen=True)
class SheetSpec:
    level: str
    sheet_name: str
    columns: tuple[Column, ...]
    key_fields: tuple[str, ...]


PRODUCT_COLUMNS = (
    Column("code", ("Código", "Codigo"), "text", required=True),
    Column("name", ("Nombre de Producto",), "text", required=True),
    Column("ticker_isin", ("Ticker / ISIN", "Ticker / ISIN (si aplica)"), "text"),
    Column("manager", ("Nombre Gestor",), "text"),
    Column("asset_class", ("Clase de Activo",), "allocations", fallback_100=True),
    Column("geographic_focus", ("Foco Geográfico",), "allocations"),
    Column("underlying", ("Subyacente",), "allocations", fallback_100=True),
    Column("currency", ("Moneda",), "text"),
    Column("investment_horizon", ("Horizonte de inversión",), "text"),
)

SERIES_COLUMNS = (
    Column("product_code", ("Código", "Codigo"), "text", required=True),
    Column("series", ("Serie / Clase",), "text", required=True, allow_blank=True),
    Column("management_fee_ter", ("Comisión de Gestión (TER) con IGV",), "number"),
    Column("flows_min", ("Flujos Min",), "number"),
    Column("flows_max", ("Flujos Max",), "number"),
    Column("return_min", ("Rentabilidad Min",), "number"),
    Column("return_max", ("Rentabilidad Max",), "number"),
    # The seven columns below exist in the DB since migration 4ee7302ac66b (boba-fett-mcp
    # cards); their names and types are theirs. `min_permanence_months` is NUMERIC in the
    # DB but only whole months are accepted here; `early_exit` is TEXT and keeps the
    # workbook's own wording (`Permitida` / `No permitida`).
    # The workbook lets this cell hold the text "No invertible directamente": it is read as
    # a blank cell, so the series keeps syncing and the amount is NULL.
    Column(
        "entry_minimum_usd",
        ("Monto Mínimo de Ingreso (USD)",),
        "number",
        min_value=0,
        blank_texts=("No invertible directamente",),
    ),
    Column(
        "min_permanence_months",
        ("Permanencia mínima (meses) Mínimo 1 mes", "Permanencia mínima (meses)"),
        "integer",
        min_value=1,
    ),
    Column("early_exit", ("Salida antes de plazo",), "optional_text"),
    Column("penalty_pct", ("Penalidad (%)",), "number", min_value=0, max_value=1),
    Column(
        "has_insurance",
        ("Tiene seguro (Sí/No)", "Tiene seguro"),
        "boolean",
        true_values=("Sí", "Si"),
        false_values=("No",),
    ),
    Column("maturity_date", ("Fecha de Vencimiento",), "date"),
)

ADMIN_COLUMNS = (
    Column("product_code", ("Código", "Codigo"), "text", required=True),
    Column("administrator", ("Administrador",), "text", required=True),
    Column("series", ("Serie / Clase",), "text", required=True, allow_blank=True),
    Column("custody_fee", ("Custodia con IGV",), "number"),
    Column("buy_commission", ("Comisión de Compra (Con IGV)", "Comisión de Compra"), "number"),
    Column("sell_commission", ("Comisión de Venta (Con IGV)", "Comisión de Venta"), "number"),
    Column("billing_currency", ("Moneda de Cobro",), "text"),
    Column("minimum_usd", ("Mínimo (USD)",), "number"),
    Column("min_commission_usd", ("Comisión Mín. (USD)",), "number"),
    Column("fixed_sale_cost_usd", ("Costo fijo de venta (USD)",), "number", min_value=0),
)

# Parents first: the diff and a later apply step both rely on this order.
SHEETS = (
    SheetSpec(LEVEL_PRODUCT, SHEET_PRODUCTS, PRODUCT_COLUMNS, ("code",)),
    SheetSpec(LEVEL_SERIES, SHEET_SERIES, SERIES_COLUMNS, ("product_code", "series")),
    SheetSpec(
        LEVEL_ADMIN,
        SHEET_ADMINS,
        ADMIN_COLUMNS,
        ("product_code", "series", "administrator"),
    ),
)


@dataclass(frozen=True)
class NormalizedSettings:
    """Settings of this sync on top of the Azure and site ones that
    `catalog_sync.config.Settings` already reads. The flag is its own so that
    turning this sync on never turns on the one for `product_catalog`."""

    sync_enabled: bool
    file_path: str | None = None

    @classmethod
    def from_env(cls) -> NormalizedSettings:
        return cls(
            sync_enabled=os.environ.get("SHAREPOINT_NORMALIZED_SYNC_ENABLED", "false")
            .strip()
            .lower()
            == "true",
            file_path=os.environ.get("SHAREPOINT_NORMALIZED_FILE_PATH"),
        )
