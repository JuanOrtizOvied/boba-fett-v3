"use client";

import { useEffect, useState } from "react";
import {
  SHEET_NAME,
  getSyncStatus,
  issueReasonText,
  syncErrorText,
  type EntityKind,
  type SyncStatus,
} from "@/lib/entityScores";
import { formatDateTime } from "@/lib/format";

/** What the last Excel sync did for one table: when it ran and what it could not apply.
 * Give it `key={kind}`, so each tab reads and folds its own. */
export function EntityScoreSyncNotice({ kind }: { kind: EntityKind }) {
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    getSyncStatus(kind, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setStatus(result);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setFailed(err instanceof Error ? err.message : null);
      });
    return () => controller.abort();
  }, [kind]);

  // The table works without this: a problem here is only mentioned.
  if (failed !== null) return <p className="text-xs text-sabbi-neutral-500">{failed}</p>;
  if (status === null || status.last_run_at === null) return null;

  const { error, issues } = status;
  const count = issues.length;
  const panelId = `sync-issues-${kind}`;

  return (
    <section aria-label="Sincronización con el Excel" className="flex min-w-0 flex-col gap-2">
      <p className="text-xs text-sabbi-neutral-500">
        Última sincronización con el Excel: {formatDateTime(status.last_run_at)}
      </p>

      {error && (
        <p
          role="alert"
          className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700"
        >
          {syncErrorText(error)}
        </p>
      )}

      {count > 0 && (
        <div className="rounded-lg border border-sabbi-neutral-200 bg-white">
          <button
            type="button"
            aria-expanded={open}
            aria-controls={panelId}
            onClick={() => setOpen((value) => !value)}
            className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm font-medium text-sabbi-neutral-900 hover:bg-sabbi-neutral-50"
          >
            <span className="flex items-center gap-2">
              <span className="rounded-full bg-sabbi-gold px-1.5 text-[11px] font-bold">
                {count}
              </span>
              {count === 1 ? "fila" : "filas"} de la hoja “{SHEET_NAME[kind]}” con observaciones
            </span>
            <span aria-hidden="true">{open ? "▲" : "▼"}</span>
          </button>
          {open && (
            <div id={panelId} className="max-h-72 overflow-auto border-t border-sabbi-neutral-200">
              <table className="w-full text-left text-sm">
                <thead className="text-xs text-sabbi-neutral-500">
                  <tr>
                    <th scope="col" className="px-3 py-1.5 font-medium">
                      Fila
                    </th>
                    <th scope="col" className="px-3 py-1.5 font-medium">
                      Nombre
                    </th>
                    <th scope="col" className="px-3 py-1.5 font-medium">
                      Score en el Excel
                    </th>
                    <th scope="col" className="px-3 py-1.5 font-medium">
                      Motivo
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {issues.map((issue) => (
                    <tr
                      key={`${issue.row_number}-${issue.reason}`}
                      className="border-t border-sabbi-neutral-100 align-top"
                    >
                      <td className="px-3 py-1.5">{issue.row_number}</td>
                      <td className="px-3 py-1.5">{issue.name}</td>
                      <td className="px-3 py-1.5">{issue.value === "" ? "Vacío" : issue.value}</td>
                      <td className="px-3 py-1.5 text-sabbi-neutral-600">
                        {issueReasonText(issue.reason)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
