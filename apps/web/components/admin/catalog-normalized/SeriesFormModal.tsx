"use client";

import { useState } from "react";
import { useToast } from "@/components/ui/Toast";
import type {
  CatalogProductSeries,
  CatalogSeriesCreateInput,
  CatalogSeriesUpdateInput,
} from "@/lib/normalized-catalog-types";
import {
  EARLY_EXIT_OPTIONS,
  SERIES_FIELD_LABELS as L,
} from "@/lib/normalized-field-labels";
import {
  AmountField,
  DateField,
  FractionField,
  IntegerField,
  ModalShell,
  SelectField,
  TextField,
  YesNoField,
  boolToField,
  numberToField,
  parseOptionalBool,
  parseOptionalNumber,
  sendJson,
} from "./shared";

const BASE = "/api/admin/normalized-catalog/series";

/** Create (series === null) or edit a series; the series label is immutable. */
export default function SeriesFormModal({
  productCode,
  series,
  onClose,
  onSaved,
}: {
  productCode: string;
  series: CatalogProductSeries | null;
  onClose: () => void;
  onSaved: () => Promise<void> | void;
}) {
  const { toast } = useToast();
  const isEdit = series !== null;
  const [label, setLabel] = useState(series?.series ?? "");
  const [ter, setTer] = useState(numberToField(series?.management_fee_ter));
  const [flowsMin, setFlowsMin] = useState(numberToField(series?.flows_min));
  const [flowsMax, setFlowsMax] = useState(numberToField(series?.flows_max));
  const [returnMin, setReturnMin] = useState(numberToField(series?.return_min));
  const [returnMax, setReturnMax] = useState(numberToField(series?.return_max));
  const [entryMin, setEntryMin] = useState(numberToField(series?.entry_minimum_usd));
  const [permanence, setPermanence] = useState(numberToField(series?.min_permanence_months));
  const [earlyExit, setEarlyExit] = useState(series?.early_exit ?? "");
  const [penalty, setPenalty] = useState(numberToField(series?.penalty_pct));
  const [insurance, setInsurance] = useState(boolToField(series?.has_insurance));
  const [maturity, setMaturity] = useState(series?.maturity_date ?? "");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const handleSubmit = async () => {
    setErrorMessage(null);
    setIsSubmitting(true);
    try {
      // Raw fractions: what is typed is what is stored (no x100 conversion).
      const numeric: CatalogSeriesUpdateInput = {
        management_fee_ter: parseOptionalNumber(ter),
        flows_min: parseOptionalNumber(flowsMin),
        flows_max: parseOptionalNumber(flowsMax),
        return_min: parseOptionalNumber(returnMin),
        return_max: parseOptionalNumber(returnMax),
        entry_minimum_usd: parseOptionalNumber(entryMin),
        min_permanence_months: parseOptionalNumber(permanence),
        early_exit: earlyExit || null,
        penalty_pct: parseOptionalNumber(penalty),
        has_insurance: parseOptionalBool(insurance),
        maturity_date: maturity || null,
      };
      if (isEdit) {
        await sendJson("PATCH", `${BASE}/${series.id}`, numeric, "No se pudo actualizar la serie");
      } else {
        const body: CatalogSeriesCreateInput = {
          product_code: productCode,
          series: label.trim(),
          ...numeric,
        };
        await sendJson("POST", BASE, body, "No se pudo crear la serie");
      }
      await onSaved();
      toast(isEdit ? "Serie actualizada." : "Serie creada con éxito.", "success");
      onClose();
    } catch (err) {
      const message = err instanceof Error ? err.message : "Error desconocido";
      setErrorMessage(message);
      toast(message);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <ModalShell
      title={isEdit ? "Editar serie" : "Nueva serie"}
      onClose={onClose}
      errorMessage={errorMessage}
      submitLabel={isEdit ? "Guardar" : "Crear"}
      isSubmitting={isSubmitting}
      submitDisabled={label.trim() === ""}
      onSubmit={() => void handleSubmit()}
    >
      <TextField label="Producto" value={productCode} onChange={() => {}} disabled />
      <TextField label="Serie" value={label} onChange={setLabel} required disabled={isEdit} />
      <FractionField label={L.management_fee_ter} value={ter} onChange={setTer} />
      <FractionField label={L.flows_min} value={flowsMin} onChange={setFlowsMin} />
      <FractionField label={L.flows_max} value={flowsMax} onChange={setFlowsMax} />
      <FractionField label={L.return_min} value={returnMin} onChange={setReturnMin} />
      <FractionField label={L.return_max} value={returnMax} onChange={setReturnMax} />
      <AmountField label={L.entry_minimum_usd} value={entryMin} onChange={setEntryMin} />
      <IntegerField label={L.min_permanence_months} value={permanence} onChange={setPermanence} />
      <SelectField
        label={L.early_exit}
        value={earlyExit}
        onChange={setEarlyExit}
        options={EARLY_EXIT_OPTIONS}
      />
      <FractionField label={L.penalty_pct} value={penalty} onChange={setPenalty} />
      <YesNoField label={L.has_insurance} value={insurance} onChange={setInsurance} />
      <DateField label={L.maturity_date} value={maturity} onChange={setMaturity} />
    </ModalShell>
  );
}
