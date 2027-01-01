import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import BankTransactions from "./BankTransactions";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { openFilters } from "../test/filters";

// "Sync transactions" result reporting. A failed sync used to land
// in the same green success banner as a good one, so an operator
// saw "Bank feed unavailable" styled as a win. Success is now a
// success toast; failure is an error toast (role="alert").

const syncBankTransactions = vi.fn();
const useBankTransactions = vi.fn();
const EMPTY = {
  data: {
    rows: [], total: 0, page: 1, per_page: 50, total_pages: 1,
    page_total_cents: 0, uncategorized_count: 0,
  },
  isLoading: false, isError: false, refetch: vi.fn(),
};

const useAchSetup = vi.fn();
const useBatches = vi.fn();
const features = vi.fn<() => string[] | undefined>(() => undefined);
vi.mock("../api/account", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/account")>()),
  useSessionStatus: () => ({ data: { features: features() } }),
}));
const acceptAchPull = vi.fn();
const unmatchAchPull = vi.fn();
vi.mock("../api/batches", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/batches")>();
  return {
    ...real,
    useBatches: (...a: unknown[]) => useBatches(...a),
    useAchSetup: () => useAchSetup() ?? { data: { small_difference: 5 } },
    acceptAchPull: (...a: unknown[]) => acceptAchPull(...a),
    unmatchAchPull: (...a: unknown[]) => unmatchAchPull(...a),
  };
});

vi.mock("../api/bankSync", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/bankSync")>();
  return {
    ...real,
    syncBankTransactions: (...a: unknown[]) => syncBankTransactions(...a),
    useBankAccounts: () => ({ data: { rows: [] }, isLoading: false, isError: false }),
    useBankCategories: () => ({ data: { groups: [] }, isLoading: false, isError: false }),
    useBankTransactions: (...a: unknown[]) => useBankTransactions(...a) ?? EMPTY,
  };
});

function renderPage(at = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[at]}>
          <BankTransactions />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

describe("BankTransactions sync", () => {
  beforeEach(() => {
    syncBankTransactions.mockReset();
  });

  it("reports a successful sync as a success toast", async () => {
    syncBankTransactions.mockResolvedValue({ new_rows: 3 });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: /sync transactions/i }));
    const msg = await screen.findByText("Synced 3 new transactions.");
    expect(msg.closest("[role]")).toHaveAttribute("role", "status");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("uses the singular for one new row", async () => {
    syncBankTransactions.mockResolvedValue({ new_rows: 1 });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: /sync transactions/i }));
    expect(await screen.findByText("Synced 1 new transaction.")).toBeInTheDocument();
  });

  it("reports a failed sync as an error, with the server's message", async () => {
    syncBankTransactions.mockRejectedValue(
      new ApiError(502, "Bank feed unavailable", null),
    );
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: /sync transactions/i }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Bank feed unavailable");
    expect(screen.queryByText(/^Synced/)).not.toBeInTheDocument();
  });

  it("falls back to a generic message for a non-API failure", async () => {
    syncBankTransactions.mockRejectedValue(new TypeError("fetch failed"));
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: /sync transactions/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Sync failed.");
  });

  it("re-enables the button once the sync settles", async () => {
    syncBankTransactions.mockRejectedValue(new Error("x"));
    renderPage();
    const btn = screen.getByRole("button", { name: /sync transactions/i });
    await userEvent.click(btn);
    await waitFor(() => expect(btn).not.toBeDisabled());
  });
});

describe("BankTransactions list", () => {
  const row = {
    id: 5, posted_at: "2026-10-03T12:00:00", description: "REMOTE DEPOSIT FEE",
    account_id: 1, account_label: "MSB ••0230", category_slug: "",
    amount: -2.5, amount_cents: -250, booked_on: null,
  };
  const last = () => useBankTransactions.mock.lastCall![0];

  beforeEach(() => {
    useBankTransactions.mockReset();
    useBankTransactions.mockReturnValue({
      ...EMPTY,
      data: {
        ...EMPTY.data, rows: [row], total: 70, total_pages: 2,
        page_total_cents: -250,
      },
    });
    window.localStorage.removeItem("db.page_size.bank-transactions");
  });

  it("shows rows, the row range and the page total", () => {
    renderPage();
    expect(screen.getByText("REMOTE DEPOSIT FEE")).toBeInTheDocument();
    expect(screen.getByText("Showing 1–1 of 70")).toBeInTheDocument();
    expect(screen.getByText(/Page total/)).toHaveTextContent("-$2.50");
    expect(last()).toMatchObject({ sort: "posted", dir: "desc", page: 1, per_page: 50 });
  });

  it("searches as you type, from two characters, back on page 1", async () => {
    const user = userEvent.setup();
    renderPage("/?page=2");
    expect(last().page).toBe(2);
    await user.type(screen.getByLabelText("Search"), "f");
    expect(last().q).toBe("");
    await user.type(screen.getByLabelText("Search"), "ee");
    await waitFor(() => expect(last()).toMatchObject({ q: "fee", page: 1 }));
  });

  it("sorts by a clicked column and changes rows per page", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: /Amount/ }));
    await waitFor(() => expect(last()).toMatchObject({ sort: "amount", dir: "desc" }));
    await user.selectOptions(screen.getByLabelText("Rows per page"), "100");
    await waitFor(() => expect(last().per_page).toBe(100));
  });
});

describe("Reconcile's ACH batches tab", () => {
  const BATCH = {
    id: 3, company: "Intermex", ach_date: "2026-12-14", batch_ref: "ACH-INTERMEX-1",
    ach_amount: 1000, transfers_total: 1000, variance: 0, transfer_count: 2,
    status: "Cleared", card_credit: 0, payout_credit: 0,
  };
  beforeEach(() => {
    setCurrentIdentity(TEST_ADMIN);
    useBankTransactions.mockReset();
    useBatches.mockReturnValue({
      data: { rows: [BATCH], total: 1, page: 1, total_pages: 1 },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
  });

  it("lists every batch and drops the bank list's own sorting", async () => {
    renderPage("/?sort=amount&dir=asc&page=3");
    await userEvent.click(screen.getByRole("tab", { name: "ACH batches" }));
    expect(screen.getByLabelText("Open batch ACH-INTERMEX-1")).toHaveTextContent("$1,000.00");
    expect(useBatches.mock.lastCall![0]).toMatchObject({ sort: "ach_date", direction: "desc", page: 1 });
    expect(screen.getByRole("link", { name: "+ New batch" })).toHaveAttribute("href", "/batches/new");
    // Sorting the batches never asks the bank for a column it lacks.
    await userEvent.click(screen.getByRole("button", { name: /Company/ }));
    expect(useBankTransactions.mock.lastCall![0]).toMatchObject({ sort: "posted", page: 1 });
  });

  it("is not offered without batches.read, and its link opens Needs you", () => {
    setCurrentIdentity({
      ...TEST_ADMIN,
      permissions: TEST_ADMIN.permissions.filter((p) => p !== "batches.read"),
    });
    renderPage("/?tab=batches");
    expect(screen.queryByRole("tab", { name: "ACH batches" })).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Needs you/ })).toHaveAttribute("aria-selected", "true");
  });

  it("is not offered to a store without money services", () => {
    features.mockReturnValue(["bank_sync"]);
    renderPage();
    expect(screen.queryByRole("tab", { name: "ACH batches" })).not.toBeInTheDocument();
    features.mockReturnValue(undefined);
  });
});

// Tabs: rows still needing a person (the bell's rule, worked out by
// the server) are the default view, Needs you; tagged / matched /
// dismissed rows sit under Done; Waiting for the bank lists what the
// books expect. The tab lives in the URL; there is no All any more.
describe("BankTransactions tabs", () => {
  const last = () => useBankTransactions.mock.lastCall![0];

  beforeEach(() => {
    useBankTransactions.mockReset();
    useBankTransactions.mockReturnValue({
      ...EMPTY,
      data: { ...EMPTY.data, to_reconcile_count: 4, reconciled_count: 12 },
    });
  });

  it("opens on Needs you, with each tab's count, and has no All", () => {
    renderPage();
    expect(last()).toMatchObject({ tab: "to_reconcile" });
    expect(screen.getByRole("tab", { name: "Needs you (4)" }))
      .toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Done (12)" }))
      .toHaveAttribute("aria-selected", "false");
    expect(screen.getByRole("tab", { name: /Waiting for the bank/ })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "All" })).not.toBeInTheDocument();
  });

  it("Done changes the list and comes back to page 1", async () => {
    const user = userEvent.setup();
    renderPage("/?page=2");
    await user.click(screen.getByRole("tab", { name: "Done (12)" }));
    await waitFor(() => expect(last()).toMatchObject({ tab: "reconciled", page: 1 }));
    expect(screen.getByRole("tab", { name: "Done (12)" }))
      .toHaveAttribute("aria-selected", "true");
    await user.click(screen.getByRole("tab", { name: "Needs you (4)" }));
    await waitFor(() => expect(last()).toMatchObject({ tab: "to_reconcile" }));
  });

  it("reads the tab back from the URL; an unknown one or an old All is Needs you", () => {
    renderPage("/?tab=reconciled");
    expect(last()).toMatchObject({ tab: "reconciled" });
    renderPage("/?tab=nonsense");
    expect(last()).toMatchObject({ tab: "to_reconcile" });
    renderPage("/?tab=all");
    expect(last()).toMatchObject({ tab: "to_reconcile" });
  });

  it("shows a dash, not a wrong count, while the list loads", () => {
    useBankTransactions.mockReturnValue({ ...EMPTY, data: undefined, isLoading: true });
    renderPage();
    expect(screen.getByRole("tab", { name: "Needs you (—)" })).toBeInTheDocument();
  });

  it("no longer carries the old Uncategorized only box", () => {
    renderPage();
    expect(screen.queryByText("Uncategorized only")).not.toBeInTheDocument();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("tab", { name: "Requiere su atención (4)" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Listos (12)" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Esperando al banco/ })).toBeInTheDocument();
  });
});


describe("BankTransactions in Spanish", () => {
  const row = {
    id: 5, posted_at: "2026-10-03T12:00:00", description: "REMOTE DEPOSIT FEE",
    account_id: 1, account_label: "MSB ••0230", category_slug: "",
    amount: -2.5, amount_cents: -250, booked_on: null,
  };

  beforeEach(() => {
    syncBankTransactions.mockReset();
    useBankTransactions.mockReset();
    useBankTransactions.mockReturnValue({
      ...EMPTY,
      data: { ...EMPTY.data, rows: [row], total: 1, uncategorized_count: 1, page_total_cents: -250 },
    });
  });

  it("the filters, columns and row controls read in Spanish", () => {
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: "Conciliar" })).toBeInTheDocument();
    for (const name of ["Fecha", "Descripción", "Cuenta", "Qué hacer", "Monto"]) {
      expect(screen.getByRole("columnheader", { name: new RegExp(name) })).toBeInTheDocument();
    }
    expect(screen.getByRole("option", { name: "— sin categoría —" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Crear una regla" })).toBeInTheDocument();
    expect(screen.getByText(/Total de la página/)).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["bankTxn."])).toEqual([]);
  });

  it("a sync reports in Spanish, one or many", async () => {
    setLanguage("es");
    syncBankTransactions.mockResolvedValue({ new_rows: 1 });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Sincronizar movimientos" }));
    expect(await screen.findByText("Se sincronizó 1 movimiento nuevo.")).toBeInTheDocument();
  });

  it("the make-a-rule popup and its form read in Spanish", async () => {
    setLanguage("es");
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Crear una regla" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Crear una regla con este movimiento" })).toBeInTheDocument();
    expect(within(dialog).getByText("Si")).toBeInTheDocument();
    expect(within(dialog).getByText("Entonces")).toBeInTheDocument();
    expect(within(dialog).getByRole("option", { name: "contiene" })).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Crear regla" })).toBeInTheDocument();
    expect(englishLeftovers(dialog, ["bankTxn.", "ruleForm.", "rule."])).toEqual([]);
  });
});

// Reconcile, simple for a new user (owner, 2026-12-16): three tabs,
// Needs you / Done / Waiting for the bank; on Needs you each row asks
// one question in plain words with its answers right on the row
// ("What to do"); Done keeps the category and what the row is.
describe("BankTransactions as Reconcile", () => {
  const row = {
    id: 5, posted_at: "2026-10-03T12:00:00", description: "AMAZON MKTPLACE",
    account_id: 1, account_label: "Operating ••0210", category_slug: "",
    amount: -86.4, amount_cents: -8640, booked_on: null,
    answer: "to_review", review_reason: "no_rule",
  };
  const last = () => useBankTransactions.mock.lastCall![0];
  const serve = (rows: unknown[]) => useBankTransactions.mockReturnValue({
    ...EMPTY,
    data: {
      ...EMPTY.data, rows, total: rows.length,
      to_reconcile_count: rows.length, reconciled_count: 7, expected_count: 2,
    },
  });

  beforeEach(() => {
    useBankTransactions.mockReset();
    useAchSetup.mockReset();
    acceptAchPull.mockReset().mockResolvedValue({ pull: {}, learned_word: "" });
    unmatchAchPull.mockReset().mockResolvedValue({ pull: {} });
    serve([row]);
  });

  it("is called Reconcile, with its tabs and their counts", () => {
    renderPage();
    expect(screen.getByRole("heading", { name: "Reconcile" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Needs you (1)" }))
      .toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Done (7)" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Waiting for the bank (2)" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "ACH batches" })).toBeInTheDocument();
    expect(screen.getAllByRole("tab")).toHaveLength(4);
  });

  it("asks the row's question with its answer on the row", () => {
    renderPage();
    expect(screen.getByRole("columnheader", { name: /What to do/ })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /What it is/ })).not.toBeInTheDocument();
    expect(screen.getAllByText("No rule or match recognised it.").length).toBeGreaterThan(0);
    // The answer: pick a category, or "Make a rule" (= always do this).
    const table = screen.getByRole("table");
    expect(within(table).getByRole("combobox", { name: "Category" })).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Make a rule" })).toBeInTheDocument();
  });

  it("Done shows the category and what each row is", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("tab", { name: "Done (7)" }));
    await waitFor(() => expect(last()).toMatchObject({ tab: "reconciled" }));
    expect(screen.getByRole("columnheader", { name: /What it is/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /Category/ })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /What to do/ })).not.toBeInTheDocument();
  });

  it("opens a row to its panel", async () => {
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Show what this is: AMAZON MKTPLACE" }));
    expect(screen.getAllByText("No rule or match recognised it.").length).toBeGreaterThan(1);
  });

  it("has one search box and every filter behind Filters", async () => {
    renderPage();
    expect(screen.getByLabelText("Search")).toBeVisible();
    expect(screen.queryByLabelText("Sign")).toBeNull();
    const panel = await openFilters();
    for (const name of ["Account", "Category", "Sign", "From", "To"]) {
      expect(within(panel).getByLabelText(name)).toBeInTheDocument();
    }
  });

  it("says which filter is on, and takes it off", async () => {
    renderPage("/?sign=debit");
    expect(screen.getByRole("button", { name: "Filters, 1 on" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Remove filter: Sign/ }));
    expect(screen.getByRole("button", { name: "Filters" })).toBeInTheDocument();
  });

  it("the Waiting tab swaps the list for what the bank has not taken yet", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("tab", { name: "Waiting for the bank (2)" }));
    // What the tab holds is behind the (i) beside the tabs.
    expect(screen.queryByText(/should reach the bank/)).not.toBeInTheDocument();
    const strip = screen.getByRole("tablist").parentElement!;
    await user.click(within(strip).getByRole("button", { name: "More info" }));
    expect(screen.getByRole("tooltip")).toHaveTextContent(/should reach the bank/);
    expect(screen.queryByLabelText("Search")).not.toBeInTheDocument();
    expect(screen.queryByText("AMAZON MKTPLACE")).not.toBeInTheDocument();
  });

  it.each([
    ["money services", ["module_money_services"], true, false],
    ["Retail", ["module_price_book"], false, true],
    ["both", ["module_money_services", "module_price_book"], true, true],
  ])("the Waiting tab's help speaks of what a store with %s has", async (_who, on, msb, invoices) => {
    features.mockReturnValue(on);
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("tab", { name: "Waiting for the bank (2)" }));
    const strip = screen.getByRole("tablist").parentElement!;
    await user.click(within(strip).getByRole("button", { name: "More info" }));
    const tip = screen.getByRole("tooltip").textContent!;
    expect([/should reach the bank/.test(tip), /Checks you wrote to vendors/.test(tip)])
      .toEqual([msb, invoices]);
    features.mockReturnValue(undefined);
  });

  it("puts the rarer tools in the header menu", async () => {
    renderPage();
    expect(screen.getByRole("button", { name: /sync transactions/i })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "More actions" }));
    const menu = await screen.findByRole("menu");
    const items = within(menu).getAllByRole("menuitem").map((i) => i.textContent);
    expect(items).toEqual(expect.arrayContaining(["Bank & rules", "Manage accounts"]));
    // Nothing is in the daily book twice: no entry for it.
    expect(screen.queryByRole("menuitem", { name: /twice/ })).not.toBeInTheDocument();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: "Conciliar" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["reconcile."])).toEqual([]);
    setLanguage("en");
  });

  // ── An ACH pull off the daily book ───────────────────────────
  const pullRow = (bankCents: number) => ({
    ...row, id: 9, description: "ACH INTERMEX", account_label: "MSB ••0230",
    amount: bankCents / 100, amount_cents: bankCents,
    answer: "to_review", review_reason: "ach_amount_off",
    ach_pull: {
      schedule_id: 3, company: "Intermex", stream: "transfers",
      scheduled_on: "2026-11-09", state: "review", expected_cents: 120_000,
      days: ["2026-11-05", "2026-11-06"],
    },
  });

  it("a small difference is one click onto ACH differences", async () => {
    serve([pullRow(-120_337)]);                // $3.37 more than the book
    renderPage();
    expect(screen.getByText(/The bank took \$1,203\.37; the daily book says \$1,200\.00/))
      .toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Accept, $3.37 to ACH differences" }));
    await waitFor(() => expect(acceptAchPull).toHaveBeenCalledWith({
      schedule_id: 3, scheduled_on: "2026-11-09", bank_transaction_id: 9,
      pl_slug: "ach_differences",
    }));
    expect(await screen.findByText("Pull accepted.")).toBeInTheDocument();
  });

  it("the bank took a lot less: a company credit, or the daily book is missing something", async () => {
    serve([pullRow(-115_000)]);                // $50 less
    renderPage();
    expect(screen.queryByRole("button", { name: /ACH differences/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Daily book is missing something\?/)).toBeInTheDocument();
    const days = screen.getAllByRole("link", { name: /Nov/ });
    expect(days.map((a) => a.getAttribute("href"))).toEqual([
      "/daily/edit?date=2026-11-05", "/daily/edit?date=2026-11-06",
    ]);
    await userEvent.click(screen.getByRole("button", { name: "Company credit or bonus ($50.00)" }));
    await waitFor(() => expect(acceptAchPull).toHaveBeenCalledWith(
      expect.objectContaining({ bank_transaction_id: 9, pl_slug: "pl_mt_commission_in_bank" })));
  });

  it("the bank took a lot more: only the daily book can be missing a send", () => {
    serve([pullRow(-125_000)]);                // $50 more
    renderPage();
    expect(screen.queryByRole("button", { name: /Company credit/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /ACH differences/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Daily book is missing a send\?/)).toBeInTheDocument();
    expect(acceptAchPull).not.toHaveBeenCalled();
  });

  it("a store whose small difference is $0 is always asked", () => {
    useAchSetup.mockReturnValue({ data: { small_difference: 0 } });
    serve([pullRow(-120_001)]);                // one cent more
    renderPage();
    expect(screen.queryByRole("button", { name: /ACH differences/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Daily book is missing a send\?/)).toBeInTheDocument();
  });

  it("Not this pull lets the bank row go, after a confirm", async () => {
    serve([pullRow(-115_000)]);
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Not this pull" }));
    expect(unmatchAchPull).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Not this pull" }));
    await waitFor(() => expect(unmatchAchPull).toHaveBeenCalledWith({
      schedule_id: 3, scheduled_on: "2026-11-09",
    }));
  });

  it("a refused answer says so on the row", async () => {
    acceptAchPull.mockRejectedValue(new ApiError(422, "This difference is bigger than the store's small difference.", null));
    serve([pullRow(-120_337)]);
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Accept, $3.37 to ACH differences" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/bigger than the store's small difference/);
  });

  it("without batches.update the pull's answers are hidden", () => {
    setCurrentIdentity({
      ...TEST_ADMIN,
      permissions: TEST_ADMIN.permissions.filter((p) => p !== "batches.update"),
    });
    try {
      serve([pullRow(-115_000)]);
      renderPage();
      for (const name of [/Company credit/, /Not this pull/]) {
        expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
      }
      // The question still shows: someone else can answer it.
      expect(screen.getByText(/The bank took \$1,150\.00/)).toBeInTheDocument();
    } finally {
      setCurrentIdentity(TEST_ADMIN);
    }
  });

  it("money typed already: the question, and the button to answer it", async () => {
    serve([{ ...row, review_reason: "entries_fit", books_status: "suggested" }]);
    renderPage();
    expect(screen.getByText("The daily book already has this amount. Is it the same money?")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "See it and answer" })).toBeInTheDocument();
  });
});
