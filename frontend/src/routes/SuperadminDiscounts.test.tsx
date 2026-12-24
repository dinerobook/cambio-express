import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminDiscounts from "./SuperadminDiscounts";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import type { DiscountCodeRow } from "../api/featureFlags";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { tipText } from "../test/tips";

// Superadmin discount codes: list + enable / disable toggle. The
// toggle sends the OPPOSITE of the row's current state.

const toggleDiscount = vi.fn();
const refetch = vi.fn();
let state: {
  data?: { rows: DiscountCodeRow[]; total: number };
  isLoading: boolean; isError: boolean; error?: unknown;
};

vi.mock("../api/featureFlags", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/featureFlags")>();
  return {
    ...real,
    useDiscounts: () => ({ ...state, refetch }),
    toggleDiscount: (...a: unknown[]) => toggleDiscount(...a),
  };
});

function row(id: number, code: string, over: Partial<DiscountCodeRow> = {}): DiscountCodeRow {
  return {
    id, code, label: code, percent_off: 20, amount_off_cents: null,
    value_label: "20% off", duration: "repeating", duration_in_months: 3,
    max_redemptions: 10, redeemed_count: 4, expires_at: "2026-12-31T00:00:00",
    is_active: true, is_redeemable: true, ...over,
  } as DiscountCodeRow;
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter>
          <SuperadminDiscounts />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

describe("SuperadminDiscounts", () => {
  beforeEach(() => {
    setCurrentIdentity({ ...TEST_ADMIN, role: "superadmin", store_id: null, permissions: [] });
    toggleDiscount.mockReset();
    toggleDiscount.mockResolvedValue({});
    state = {
      data: {
        rows: [
          row(1, "SPRING20"),
          row(2, "OLDCODE", { is_active: false, is_redeemable: false, max_redemptions: null }),
        ],
        total: 2,
      },
      isLoading: false, isError: false,
    };
  });

  it("lists the codes with their status", () => {
    renderPage();
    const spring = screen.getByText("SPRING20").closest("tr")!;
    expect(spring).toHaveTextContent("20% off");
    expect(spring).toHaveTextContent("3 mo");
    expect(spring).toHaveTextContent("4 / 10");
    expect(within(spring).getByText("Redeemable")).toBeInTheDocument();
    const old = screen.getByText("OLDCODE").closest("tr")!;
    expect(within(old).getByText("Disabled")).toBeInTheDocument();
    // The shared list count, like every list (UI-STANDARDS §7).
    expect(screen.getByText("Showing 1–2 of 2")).toBeInTheDocument();
    expect(screen.getByText("Make and change codes in the Stripe Dashboard.")).toBeInTheDocument();
  });

  it("builds the value from the numbers, a fixed amount with the money format", () => {
    state.data = {
      rows: [row(3, "FIVEOFF", { percent_off: null, amount_off_cents: 500, value_label: "server words" })],
      total: 1,
    };
    renderPage();
    const five = screen.getByText("FIVEOFF").closest("tr")!;
    expect(five).toHaveTextContent("$5.00 off");
    expect(five).not.toHaveTextContent("server words");
  });

  it("says the truth when nothing is saved here: codes live in Stripe", () => {
    state = { data: { rows: [], total: 0 }, isLoading: false, isError: false };
    renderPage();
    expect(screen.getByText("No codes saved here")).toBeInTheDocument();
    expect(screen.getByText(/made in the Stripe Dashboard and work at checkout/)).toBeInTheDocument();
    expect(tipText(screen.getByRole("heading", { level: 1 }))).toMatch(/Codes made in Stripe work at checkout/);
  });

  it("asks before turning a code off, then toasts", async () => {
    renderPage();
    const spring = screen.getByText("SPRING20").closest("tr")!;
    await userEvent.click(within(spring).getByRole("button", { name: "Disable" }));
    const dialog = await screen.findByRole("dialog", { name: "Turn off SPRING20?" });
    expect(toggleDiscount).not.toHaveBeenCalled();
    expect(within(dialog).getByText(/no longer be able to use SPRING20 at checkout/)).toBeInTheDocument();
    const confirm = within(dialog).getByRole("button", { name: "Disable" });
    expect(confirm.className).toMatch(/danger/);
    await userEvent.click(confirm);
    await waitFor(() => expect(toggleDiscount).toHaveBeenCalledWith(1, false));
    expect(await screen.findByText("SPRING20 is off: it no longer works at checkout.")).toBeInTheDocument();
  });

  it("does nothing when the question is cancelled", async () => {
    renderPage();
    const spring = screen.getByText("SPRING20").closest("tr")!;
    await userEvent.click(within(spring).getByRole("button", { name: "Disable" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(toggleDiscount).not.toHaveBeenCalled();
  });

  it("enables a disabled code at once", async () => {
    renderPage();
    const old = screen.getByText("OLDCODE").closest("tr")!;
    await userEvent.click(within(old).getByRole("button", { name: "Enable" }));
    await waitFor(() => expect(toggleDiscount).toHaveBeenCalledWith(2, true));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("shows Stripe's refusal inside the question", async () => {
    toggleDiscount.mockRejectedValue(new ApiError(
      502, "Stripe refused to change this code. Nothing was changed.", null,
    ));
    renderPage();
    const spring = screen.getByText("SPRING20").closest("tr")!;
    await userEvent.click(within(spring).getByRole("button", { name: "Disable" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Disable" }));
    expect(await within(dialog).findByText(
      "Stripe refused to change this code. Nothing was changed.",
    )).toBeInTheDocument();
  });

  it("shows an error when the list fails to load", () => {
    state = { isLoading: false, isError: true, error: new ApiError(500, "x", null) };
    renderPage();
    expect(screen.getByRole("alert")).toHaveTextContent("Could not load discount codes.");
  });

  it("offers Retry when the list fails to load", async () => {
    state = { isLoading: false, isError: true, error: new ApiError(500, "x", null) };
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("reads in Spanish: columns, durations, statuses and the toggle toast", async () => {
    state.data = {
      rows: [
        row(1, "SPRING20"),
        row(2, "OLDCODE", { is_active: false, is_redeemable: false, duration: "forever", duration_in_months: null }),
        row(3, "ONEMONTH", { duration_in_months: 1 }),
        row(4, "NEWKIND", { duration: "lifetime", duration_in_months: null }),
      ],
      total: 4,
    };
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: "Facturación" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Duración" })).toBeInTheDocument();
    expect(screen.getByText("SPRING20").closest("tr")!).toHaveTextContent("3 meses");
    expect(screen.getByText("ONEMONTH").closest("tr")!).toHaveTextContent("1 mes");
    expect(screen.getByText("OLDCODE").closest("tr")!).toHaveTextContent("para siempre");
    // A duration Stripe adds later shows as sent.
    expect(screen.getByText("NEWKIND").closest("tr")!).toHaveTextContent("lifetime");
    expect(screen.getByText("SPRING20").closest("tr")!).toHaveTextContent("20 % de descuento");
    expect(englishLeftovers(document.body, ["saDisc."])).toEqual([]);
    const spring = screen.getByText("SPRING20").closest("tr")!;
    await userEvent.click(within(spring).getByRole("button", { name: "Desactivar" }));
    const dialog = await screen.findByRole("dialog", { name: "¿Desactivar SPRING20?" });
    expect(englishLeftovers(dialog, ["saDisc."])).toEqual([]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Desactivar" }));
    expect(await screen.findByText("SPRING20 está desactivado: ya no sirve al pagar.")).toBeInTheDocument();
  });

  it("reads Stripe's refusal in Spanish", async () => {
    toggleDiscount.mockRejectedValue(new ApiError(
      502, "Stripe refused to change this code. Nothing was changed.", null,
    ));
    setLanguage("es");
    renderPage();
    const spring = screen.getByText("SPRING20").closest("tr")!;
    await userEvent.click(within(spring).getByRole("button", { name: "Desactivar" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Desactivar" }));
    expect(await within(dialog).findByText(
      "Stripe no aceptó el cambio de este código. No se cambió nada.",
    )).toBeInTheDocument();
  });
});
