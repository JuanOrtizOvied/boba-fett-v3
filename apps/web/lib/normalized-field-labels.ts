/**
 * Labels of the series and administrator fields of the normalized catalog. They
 * follow the column headers of the SharePoint workbook (sheets 2 and 3), so the
 * owners find on screen the same words they type in the Excel. One place: the
 * detail view, the forms and the change history all read it.
 */

export const SERIES_FIELD_LABELS = {
  management_fee_ter: "Comisión de Gestión (TER) con IGV",
  flows_min: "Flujos Min",
  flows_max: "Flujos Max",
  return_min: "Rentabilidad Min",
  return_max: "Rentabilidad Max",
  entry_minimum_usd: "Monto Mínimo de Ingreso (USD)",
  min_permanence_months: "Permanencia mínima (meses)",
  early_exit: "Salida antes de plazo",
  penalty_pct: "Penalidad (%)",
  has_insurance: "Tiene seguro (Sí/No)",
  maturity_date: "Fecha de Vencimiento",
} as const;

export const ADMIN_FIELD_LABELS = {
  custody_fee: "Custodia con IGV",
  buy_commission: "Comisión de Compra (Con IGV)",
  sell_commission: "Comisión de Venta (Con IGV)",
  billing_currency: "Moneda de Cobro",
  minimum_usd: "Mínimo (USD)",
  min_commission_usd: "Comisión Mín. (USD)",
  fixed_sale_cost_usd: "Costo fijo de venta (USD)",
} as const;

/** The values `early_exit` takes in the workbook today. The column is free text,
 * so a stored value outside this list is still shown and kept. */
export const EARLY_EXIT_OPTIONS = ["Permitida", "No permitida"] as const;
