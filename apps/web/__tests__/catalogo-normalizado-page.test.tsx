import { beforeEach, describe, expect, test, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import NormalizedCatalogPage from "@/app/admin/catalogo-normalizado/page";
import { fetchWithAuth } from "@/lib/fetchWithAuth";
import type {
  CatalogProductRow,
} from "@/lib/normalized-catalog-types";

vi.mock("@/lib/fetchWithAuth", () => ({
  fetchWithAuth: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ replace: vi.fn() }),
  usePathname: () => "/admin/catalogo-normalizado",
}));

const toastMock = vi.hoisted(() => vi.fn());
vi.mock("@/components/ui/Toast", () => ({
  useToast: () => ({ toast: toastMock }),
}));

const LIST_ROW: CatalogProductRow = {
  id: 1,
  code: "FND-1",
  name: "Fondo Uno",
  ticker_isin: "US0000000001",
  manager: "Gestora X",
  asset_class: [{ name: "Cash y Otros", percentage: 100 }],
  geographic_focus: [{ name: "EEUU", percentage: 100 }],
  underlying: [{ name: "Cash", percentage: 100 }],
  currency: "Dólares",
  investment_horizon: "Largo plazo",
  series: [],
};

const DETAIL: CatalogProductRow = {
  ...LIST_ROW,
  series: [
    {
      id: 10,
      product_code: "FND-1",
      series: "Serie A",
      management_fee_ter: 0.0384,
      flows_min: 0.01,
      flows_max: 0.05,
      return_min: 0.06,
      return_max: 0.09,
      entry_minimum_usd: 10000,
      min_permanence_months: 12,
      early_exit: "No permitida",
      penalty_pct: 0.236,
      has_insurance: false,
      maturity_date: "2031-07-11",
      administrators: [
        {
          id: 100,
          product_code: "FND-1",
          series: "Serie A",
          administrator: "Admin Alfa",
          custody_fee: 0.002,
          buy_commission: 0.01,
          sell_commission: 0.015,
          billing_currency: "Dólares",
          minimum_usd: 25000,
          min_commission_usd: 50,
          fixed_sale_cost_usd: 75,
        },
      ],
    },
  ],
};

function jsonResponse(body: unknown, status = 200): Response {
  return { ok: status < 400, status, json: async () => body } as Response;
}

describe("NormalizedCatalogPage", () => {
  beforeEach(() => {
    vi.mocked(fetchWithAuth).mockReset();
    toastMock.mockReset();
    vi.mocked(fetchWithAuth).mockImplementation(async (url) => {
      const u = String(url);
      if (u.startsWith("/api/admin/normalized-catalog/products/FND-1")) {
        return jsonResponse(DETAIL);
      }
      if (u.startsWith("/api/admin/normalized-catalog/products")) {
        return jsonResponse([LIST_ROW]);
      }
      return jsonResponse({}, 404);
    });
  });

  test("lists products from the list endpoint", async () => {
    render(<NormalizedCatalogPage />);

    expect(await screen.findByText("Fondo Uno")).toBeInTheDocument();
    expect(screen.getByText("FND-1")).toBeInTheDocument();
  });

  test("selecting a product fetches and renders nested series and administrators", async () => {
    const user = userEvent.setup();
    render(<NormalizedCatalogPage />);

    await user.click(await screen.findByText("Fondo Uno"));

    await waitFor(() => {
      expect(fetchWithAuth).toHaveBeenCalledWith(
        "/api/admin/normalized-catalog/products/FND-1",
        expect.anything(),
      );
    });

    expect(await screen.findByText("Serie A")).toBeInTheDocument();
    expect(screen.getByText("Admin Alfa")).toBeInTheDocument();
    // Fractions render as percentages in read views.
    expect(screen.getAllByText(/3\.84%/).length).toBeGreaterThan(0);
    // USD amounts stay plain.
    expect(screen.getByText(/25[.,]?000/)).toBeInTheDocument();
  });

  test("the series and administrator conditions are shown under the workbook headers", async () => {
    const user = userEvent.setup();
    render(<NormalizedCatalogPage />);

    await user.click(await screen.findByText("Fondo Uno"));
    await screen.findByText("Serie A");

    const valueOf = (label: string) =>
      screen.getByText(label).parentElement!.querySelector("dd")!.textContent;

    expect(valueOf("Monto Mínimo de Ingreso (USD)")).toBe("USD 10,000");
    expect(valueOf("Permanencia mínima (meses)")).toBe("12 meses");
    expect(valueOf("Salida antes de plazo")).toBe("No permitida");
    expect(valueOf("Penalidad (%)")).toBe("23.6%");
    // No is a value, not a gap.
    expect(valueOf("Tiene seguro (Sí/No)")).toBe("No");
    expect(valueOf("Fecha de Vencimiento")).toBe("11-07-2031");
    expect(valueOf("Costo fijo de venta (USD)")).toBe("USD 75");
    expect(valueOf("Custodia con IGV")).toBe("0.2%");
    expect(valueOf("Moneda de Cobro")).toBe("Dólares");
    expect(valueOf("Comisión Mín. (USD)")).toBe("USD 50");
  });

  test("blank conditions show a dash", async () => {
    const blank = {
      ...DETAIL,
      series: [
        {
          ...DETAIL.series[0],
          entry_minimum_usd: null,
          min_permanence_months: null,
          early_exit: null,
          penalty_pct: null,
          has_insurance: null,
          maturity_date: null,
          administrators: [{ ...DETAIL.series[0].administrators[0], fixed_sale_cost_usd: null }],
        },
      ],
    };
    vi.mocked(fetchWithAuth).mockImplementation(async (url) => {
      const u = String(url);
      if (u.startsWith("/api/admin/normalized-catalog/products/FND-1")) return jsonResponse(blank);
      if (u.startsWith("/api/admin/normalized-catalog/products")) return jsonResponse([LIST_ROW]);
      return jsonResponse({}, 404);
    });
    const user = userEvent.setup();
    render(<NormalizedCatalogPage />);

    await user.click(await screen.findByText("Fondo Uno"));
    await screen.findByText("Serie A");

    for (const label of [
      "Monto Mínimo de Ingreso (USD)",
      "Permanencia mínima (meses)",
      "Salida antes de plazo",
      "Penalidad (%)",
      "Tiene seguro (Sí/No)",
      "Fecha de Vencimiento",
      "Costo fijo de venta (USD)",
    ]) {
      expect(screen.getByText(label).parentElement!.querySelector("dd")!.textContent).toBe("—");
    }
  });

  test("the series form edits the new fields and sends them", async () => {
    const user = userEvent.setup();
    render(<NormalizedCatalogPage />);

    await user.click(await screen.findByText("Fondo Uno"));
    await user.click(await screen.findByRole("button", { name: /Editar serie Serie A/ }));

    const dialog = await screen.findByRole("dialog");
    // The stored values are loaded into the form.
    expect(within(dialog).getByLabelText("Monto Mínimo de Ingreso (USD)")).toHaveValue(10000);
    expect(within(dialog).getByLabelText("Permanencia mínima (meses)")).toHaveValue(12);
    expect(within(dialog).getByLabelText("Salida antes de plazo")).toHaveValue("No permitida");
    expect(within(dialog).getByLabelText("Tiene seguro (Sí/No)")).toHaveValue("false");
    expect(within(dialog).getByLabelText("Fecha de Vencimiento")).toHaveValue("2031-07-11");

    await user.selectOptions(within(dialog).getByLabelText("Salida antes de plazo"), "Permitida");
    await user.selectOptions(within(dialog).getByLabelText("Tiene seguro (Sí/No)"), "true");
    await user.click(within(dialog).getByRole("button", { name: "Guardar" }));

    await waitFor(() => {
      const patch = vi
        .mocked(fetchWithAuth)
        .mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === "PATCH");
      expect(patch).toBeDefined();
      expect(String(patch![0])).toBe("/api/admin/normalized-catalog/series/10");
      expect(JSON.parse(String((patch![1] as RequestInit).body))).toMatchObject({
        entry_minimum_usd: 10000,
        min_permanence_months: 12,
        early_exit: "Permitida",
        penalty_pct: 0.236,
        has_insurance: true,
        maturity_date: "2031-07-11",
      });
    });
  });

  test("a stored exit text outside the known list is kept in the form", async () => {
    const odd = {
      ...DETAIL,
      series: [{ ...DETAIL.series[0], early_exit: "Con penalidad" }],
    };
    vi.mocked(fetchWithAuth).mockImplementation(async (url) => {
      const u = String(url);
      if (u.startsWith("/api/admin/normalized-catalog/products/FND-1")) return jsonResponse(odd);
      if (u.startsWith("/api/admin/normalized-catalog/products")) return jsonResponse([LIST_ROW]);
      return jsonResponse({}, 404);
    });
    const user = userEvent.setup();
    render(<NormalizedCatalogPage />);

    await user.click(await screen.findByText("Fondo Uno"));
    await user.click(await screen.findByRole("button", { name: /Editar serie Serie A/ }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText("Salida antes de plazo")).toHaveValue("Con penalidad");
  });

  test("the administrator form edits the fixed sale cost", async () => {
    const user = userEvent.setup();
    render(<NormalizedCatalogPage />);

    await user.click(await screen.findByText("Fondo Uno"));
    await user.click(await screen.findByRole("button", { name: /Editar administrador Admin Alfa/ }));

    const dialog = await screen.findByRole("dialog");
    const cost = within(dialog).getByLabelText("Costo fijo de venta (USD)");
    expect(cost).toHaveValue(75);
    await user.clear(cost);
    await user.type(cost, "120");
    await user.click(within(dialog).getByRole("button", { name: "Guardar" }));

    await waitFor(() => {
      const patch = vi
        .mocked(fetchWithAuth)
        .mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === "PATCH");
      expect(patch).toBeDefined();
      expect(String(patch![0])).toBe("/api/admin/normalized-catalog/admins/100");
      expect(JSON.parse(String((patch![1] as RequestInit).body))).toMatchObject({
        fixed_sale_cost_usd: 120,
      });
    });
  });

  test("+ Nuevo producto opens the product form with an editable code", async () => {
    const user = userEvent.setup();
    render(<NormalizedCatalogPage />);

    await user.click(await screen.findByRole("button", { name: /\+ Nuevo producto/ }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Nuevo producto")).toBeInTheDocument();
    expect(within(dialog).getByLabelText(/^Código/)).toBeEnabled();
    expect(within(dialog).getByLabelText(/^Nombre/)).toBeInTheDocument();
  });

  test("series form shows a live percent hint for fractions", async () => {
    const user = userEvent.setup();
    render(<NormalizedCatalogPage />);

    await user.click(await screen.findByText("Fondo Uno"));
    await user.click(await screen.findByRole("button", { name: /\+ Serie/ }));

    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Comisión de Gestión (TER) con IGV"), "0.0384");
    expect(within(dialog).getByText("= 3.84%")).toBeInTheDocument();
  });

  describe("backfill slugs button", () => {
    const BACKFILL_URL = "/api/admin/normalized-catalog/backfill-slugs";

    function mockBackfill(body: unknown, status = 200) {
      const base = vi.mocked(fetchWithAuth).getMockImplementation()!;
      vi.mocked(fetchWithAuth).mockImplementation(async (url, init) => {
        if (String(url) === BACKFILL_URL) return jsonResponse(body, status);
        return base(url, init);
      });
    }

    test("POSTs the backfill, toasts the total and refetches the list", async () => {
      mockBackfill({
        updated: { asset_class: 2, geographic_focus: 0, underlying: 1 },
        total: 3,
      });
      const user = userEvent.setup();
      render(<NormalizedCatalogPage />);
      await screen.findByText("Fondo Uno");
      const listCalls = () =>
        vi
          .mocked(fetchWithAuth)
          .mock.calls.filter(
            ([u]) => String(u) === "/api/admin/normalized-catalog/products",
          ).length;
      const before = listCalls();

      await user.click(
        screen.getByRole("button", { name: /Generar slugs faltantes/ }),
      );

      await waitFor(() => {
        expect(fetchWithAuth).toHaveBeenCalledWith(
          BACKFILL_URL,
          expect.objectContaining({ method: "POST" }),
        );
      });
      await waitFor(() => {
        expect(toastMock).toHaveBeenCalledWith(
          expect.stringContaining("Slugs generados: 3"),
          "success",
        );
      });
      await waitFor(() => expect(listCalls()).toBeGreaterThan(before));
    });

    test("toasts that nothing was missing when total is 0", async () => {
      mockBackfill({
        updated: { asset_class: 0, geographic_focus: 0, underlying: 0 },
        total: 0,
      });
      const user = userEvent.setup();
      render(<NormalizedCatalogPage />);
      await screen.findByText("Fondo Uno");

      await user.click(
        screen.getByRole("button", { name: /Generar slugs faltantes/ }),
      );

      await waitFor(() => {
        expect(toastMock).toHaveBeenCalledWith("No faltaban slugs", "success");
      });
    });

    test("shows an error toast when the request fails", async () => {
      mockBackfill({ detail: "boom" }, 500);
      const user = userEvent.setup();
      render(<NormalizedCatalogPage />);
      await screen.findByText("Fondo Uno");

      await user.click(
        screen.getByRole("button", { name: /Generar slugs faltantes/ }),
      );

      await waitFor(() => expect(toastMock).toHaveBeenCalled());
      expect(toastMock.mock.calls[0][0]).toContain("boom");
    });
  });
});
