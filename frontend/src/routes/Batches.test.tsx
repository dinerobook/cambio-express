import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Batches from "./Batches";
import { BATCH_STATUS_TONES } from "../api/batches";
import { Pill, ToastProvider, type PillTone } from "../components/ui";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";

// ACH batches list: money columns follow invariant 9
// (transfers_total = sum of send_amount + federal_tax, computed by the
// server), variance is signed, status uses the shared tone map, sort
// lives in the URL, and "+ New batch" needs batches.create.

const useBatches = vi.fn();

vi.mock("../api/batches", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/batches")>();
  return {
    ...real,
    useBatches: (o: unknown) => useBatches(o),
  };
});

const base = {
  company: "Intermex", reconciled: false, transfer_dates: "", notes: "",
  expected_ach: 0, card_credit: 0, card_credit_from: "",
  card_credit_next: 0, card_credit_next_to: "",
  payout_credit: 0, payout_credit_next: 0,
};
const rows = [
  {
    ...base, id: 1, ach_date: "2026-10-01", batch_ref: "REF-1",
    ach_amount: 1000, transfers_total: 1050.5, variance: -50.5,
    transfer_count: 4, status: "Pending",
  },
  {
    ...base, id: 2, ach_date: "2026-09-20", batch_ref: "REF-2",
    company: "Maxi", ach_amount: 800, transfers_total: 800, variance: 0,
    transfer_count: 2, status: "Cleared",
  },
  {
    ...base, id: 3, ach_date: "2026-09-10", batch_ref: "REF-3",
    ach_amount: 300, transfers_total: 250, variance: 50,
    transfer_count: 1, status: "Mystery",
  },
];

function LocationProbe() {
  const l = useLocation();
  return <div data-testid="loc">{l.pathname}{l.search}</div>;
}

function renderPage(path = "/batches") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="*" element={<><Batches /><LocationProbe /></>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

// The inline style the shared Pill paints for a tone.
function pillStyle(tone: PillTone) {
  const { unmount, container } = render(<Pill tone={tone}>x</Pill>);
  const css = container.firstElementChild!.getAttribute("style");
  unmount();
  return css;
}

// Whoever has the bank finds the batches as a tab of Reconcile
// (BankTransactions.test.tsx); this page is for someone without it.
const NO_BANK = {
  ...TEST_ADMIN,
  permissions: TEST_ADMIN.permissions.filter((p) => p !== "bank_sync.read"),
};

describe("Batches list", () => {
  beforeEach(() => {
    setCurrentIdentity(NO_BANK);
    useBatches.mockReset();
    useBatches.mockReturnValue({
      data: { rows, total: 3, page: 1, total_pages: 1 },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
  });

  it("shows each batch's ACH amount, transfers total, count and variance", () => {
    renderPage();
    const r1 = screen.getByLabelText("Open batch REF-1");
    expect(r1).toHaveTextContent("$1,000.00");
    expect(r1).toHaveTextContent("$1,050.50");
    expect(r1).toHaveTextContent("(4)");
    expect(r1).toHaveTextContent("-$50.50");
    // Matched batch reads "+$0.00", over-paid carries a plus sign.
    expect(screen.getByLabelText("Open batch REF-2")).toHaveTextContent("+$0.00");
    expect(screen.getByLabelText("Open batch REF-3")).toHaveTextContent("+$50.00");
  });

  it("shows a debit card credit under the transfers it comes off", () => {
    useBatches.mockReturnValue({
      data: { rows: [{
        ...base, id: 9, ach_date: "2026-10-05", batch_ref: "REF-9",
        ach_amount: 197, transfers_total: 303, transfer_count: 1,
        card_credit: 106, card_credit_from: "REF-8", expected_ach: 197,
        variance: 0, status: "Pending",
      }] },
      isLoading: false, isError: false,
    });
    renderPage();
    const row = screen.getByLabelText("Open batch REF-9");
    expect(row).toHaveTextContent("-$106.00 debit card credit");
    expect(row).not.toHaveTextContent("payout credit");
    expect(row).toHaveTextContent("+$0.00");
  });

  it("shows a payout credit line", () => {
    useBatches.mockReturnValue({
      data: { rows: [{
        ...base, id: 10, ach_date: "2026-10-06", batch_ref: "REF-10",
        ach_amount: 140, transfers_total: 200, transfer_count: 1,
        payout_credit: 60, card_credit_from: "REF-9", expected_ach: 140,
        variance: 0, status: "Pending",
      }] },
      isLoading: false, isError: false,
    });
    renderPage();
    const row = screen.getByLabelText("Open batch REF-10");
    expect(row).toHaveTextContent("-$60.00 payout credit");
    expect(row).not.toHaveTextContent("debit card credit");
  });

  it("shows no credit line on a batch without one", () => {
    renderPage();
    expect(screen.queryByText(/debit card credit/)).not.toBeInTheDocument();
    expect(screen.queryByText(/payout credit/)).not.toBeInTheDocument();
  });

  it("renders status pills with the shared tone map", () => {
    renderPage();
    const pending = within(screen.getByLabelText("Open batch REF-1")).getByText("Pending");
    const cleared = within(screen.getByLabelText("Open batch REF-2")).getByText("Cleared");
    const unknown = within(screen.getByLabelText("Open batch REF-3")).getByText("Mystery");
    expect(pending.getAttribute("style")).toBe(pillStyle(BATCH_STATUS_TONES.Pending));
    expect(cleared.getAttribute("style")).toBe(pillStyle(BATCH_STATUS_TONES.Cleared));
    // Unknown statuses fall back to neutral rather than crashing.
    expect(unknown.getAttribute("style")).toBe(pillStyle("neutral"));
    expect(pending.getAttribute("style")).not.toBe(cleared.getAttribute("style"));
  });

  it("sorts through the header buttons and the URL, toggling direction", async () => {
    renderPage();
    expect(useBatches).toHaveBeenLastCalledWith(
      { sort: "ach_date", direction: "desc", page: 1, perPage: 50, q: "" });
    // Money starts largest first, then flips.
    await userEvent.click(screen.getByRole("button", { name: /^ACH amount/ }));
    expect(useBatches).toHaveBeenLastCalledWith(
      { sort: "ach_amount", direction: "desc", page: 1, perPage: 50, q: "" });
    expect(screen.getByTestId("loc")).toHaveTextContent("?sort=ach_amount&dir=desc");
    await userEvent.click(screen.getByRole("button", { name: /^ACH amount/ }));
    expect(useBatches).toHaveBeenLastCalledWith(
      { sort: "ach_amount", direction: "asc", page: 1, perPage: 50, q: "" });
    expect(screen.getByRole("columnheader", { name: /ACH amount/ }))
      .toHaveAttribute("aria-sort", "ascending");
    // Text columns start A→Z.
    await userEvent.click(screen.getByRole("button", { name: /^Company/ }));
    expect(useBatches).toHaveBeenLastCalledWith(
      { sort: "company", direction: "asc", page: 1, perPage: 50, q: "" });
  });

  it("searches every batch, from the first page", async () => {
    renderPage("/batches?page=3");
    await userEvent.type(screen.getByRole("searchbox"), "maxi");
    await waitFor(() => expect(useBatches).toHaveBeenLastCalledWith(
      expect.objectContaining({ q: "maxi", page: 1 })));
  });

  it("pages through batches and keeps the page in the URL", async () => {
    useBatches.mockReturnValue({
      data: { rows, total: 120, page: 1, total_pages: 3 },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderPage("/batches?page=1");
    expect(screen.getByText("Showing 1–3 of 120")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(screen.getByTestId("loc")).toHaveTextContent("page=2");
    expect(useBatches.mock.lastCall![0]).toMatchObject({ page: 2 });
  });

  it("opens a batch from the keyboard", async () => {
    renderPage();
    screen.getByLabelText("Open batch REF-1").focus();
    await userEvent.keyboard("{Enter}");
    expect(screen.getByTestId("loc")).toHaveTextContent("/batches/1/edit");
  });

  it("opens the batch's edit page when its row is clicked", async () => {
    renderPage();
    await userEvent.click(screen.getByLabelText("Open batch REF-2"));
    expect(screen.getByTestId("loc")).toHaveTextContent("/batches/2/edit");
  });

  it("offers + New batch only with batches.create", () => {
    const { unmount } = renderPage();
    expect(screen.getByRole("link", { name: /New batch/ })).toBeInTheDocument();
    unmount();
    setCurrentIdentity({
      ...NO_BANK,
      permissions: NO_BANK.permissions.filter((p) => p !== "batches.create"),
    });
    renderPage();
    expect(screen.queryByRole("link", { name: /New batch/ })).not.toBeInTheDocument();
  });

  it("shows an empty state when there are no batches", () => {
    useBatches.mockReturnValue({
      data: { rows: [] }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderPage();
    expect(screen.getByText("No ACH batches yet")).toBeInTheDocument();
  });

  it("opens Reconcile's ACH batches tab for someone who has the bank", () => {
    setCurrentIdentity(TEST_ADMIN);
    render(
      <MemoryRouter initialEntries={["/batches"]}>
        <Routes>
          <Route path="/batches" element={<Batches />} />
          <Route path="*" element={<LocationProbe />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByTestId("loc")).toHaveTextContent("/bank-transactions?tab=batches");
  });

  it("asks a storeless login to sign in as a store admin", () => {
    setCurrentIdentity({ ...NO_BANK, store_id: null });
    renderPage();
    expect(screen.getByText(/Sign in as a store admin/)).toBeInTheDocument();
  });
});
