import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Monthly from "./Monthly";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// A Monthly P&L line opened to its rows (Monthly INVARIANTS
// "Transactions"):
//   - the P&L is the statement alone, never a list of the month
//     (owner, 2026-12-23);
//   - a line opens only for a store with `pl_transactions` on, to
//     someone who may read bank rows, and shows that line's rows;
//   - bank rows are only shown: they are answered in Reconcile, and
//     each links there.

const useMonthly = vi.fn();
const useLoggedMonths = vi.fn();
const usePLTransactions = vi.fn();
const acceptPLSuggestions = vi.fn();
const setEntryCategory = vi.fn();

vi.mock("../api/monthly", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/monthly")>();
  return {
    ...real,
    useMonthly: (...a: unknown[]) => useMonthly(...a),
    useLoggedMonths: (...a: unknown[]) => useLoggedMonths(...a),
    usePLTransactions: (...a: unknown[]) => usePLTransactions(...a),
    acceptPLSuggestions: (...a: unknown[]) => acceptPLSuggestions(...a),
    setEntryCategory: (...a: unknown[]) => setEntryCategory(...a),
  };
});

vi.mock("../api/bankSync", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/bankSync")>();
  return {
    ...real,
    usePossibleDoubles: () => ({ data: { rows: [] } }),
  };
});

const report = {
  id: 1, store_id: 1, year: 2026, month: 11,
  taxable_sales: 900, credit_card_fees: 45, total_income: 900,
  total_expenses: 45, net_profit: 855, cash_carry_forward: 0,
  bank_locked: ["credit_card_fees"], daily_fed: ["taxable_sales"],
  days_entered: 12, saved: false, money_order_count: 0, money_order_charges: 0,
  notes: "",
};

function row(over: Record<string, unknown>) {
  return {
    key: "x", source: "bank", day: "2026-11-07", description: "", amount: 0,
    line: null, bucket: null, status: "to_review", counted: false,
    bank_amount: null, txn_id: null, category_slug: "", rule_id: null,
    item_kind: "", book: "", account_label: "", report_date_override: null,
    bank_date: null, booked_on: null, suggested_slug: "", suggested_source: "",
    ...over,
  };
}

const ROWS = [
  row({
    key: "bank:7", description: "ZELLE PAYMENT", amount: 9.99, txn_id: 7,
    bank_amount: -9.99, bank_date: "2026-11-10", day: "2026-11-10",
    account_label: "Checking ••0230",
  }),
  row({
    key: "bank:8", description: "SQUARE FEES", amount: 45, txn_id: 8,
    bank_amount: -45, line: "credit_card_fees", bucket: "expense",
    status: "rule", counted: true, category_slug: "pl_credit_card_fees",
  }),
  row({
    key: "day:msb:2026-11-02:taxable_sales", source: "day", book: "msb",
    day: "2026-11-02", amount: 900, line: "taxable_sales", bucket: "income",
    status: "daily", counted: true,
  }),
];

function listOf(
  rows = ROWS, counts = { review: 1, in_pl: 2, not_pl: 0, all: 3 }, suggested = 0,
) {
  return {
    data: {
      rows, total: rows.length, page: 1, total_pages: 1, counts,
      total_income: 900, total_expenses: 45, net_profit: 855,
      days_entered: 12, days_in_month: 30, suggested,
      entry_targets: [
        { slug: "pl_accounting_charges", label: "Professional fees" },
        { slug: "plc_3", label: "Ice" },
      ],
    },
    isLoading: false, isError: false, refetch: vi.fn(),
  };
}

function ok(data: unknown) {
  return { data, isLoading: false, isError: false, refetch: vi.fn() };
}

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.pathname + loc.search}</div>;
}

const STATEMENT = "/monthly?year=2026&month=11";

function renderPage(url = `${STATEMENT}&line=taxable_sales`) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[url]}>
          <Monthly />
          <Where />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

function withPermissions(drop: string[] = []) {
  setCurrentIdentity({
    ...TEST_ADMIN,
    permissions: TEST_ADMIN.permissions.filter((p) => !drop.includes(p)),
  });
}

const where = () => screen.getByTestId("where").textContent ?? "";

beforeEach(() => {
  for (const fn of [
    useMonthly, useLoggedMonths, usePLTransactions, acceptPLSuggestions, setEntryCategory,
  ]) fn.mockReset();
  setCurrentIdentity(TEST_ADMIN);
  useMonthly.mockReturnValue(ok({ report, labels: {}, transactions_enabled: true }));
  useLoggedMonths.mockReturnValue(ok({ months: [{ year: 2026, month: 11 }] }));
  usePLTransactions.mockReturnValue(listOf());
});

describe("Monthly P&L line, opened", () => {
  it("the P&L is the statement alone, with no list of transactions", () => {
    renderPage(STATEMENT);
    expect(screen.getAllByRole("tab").map((x) => x.textContent)).toEqual(["Statement", "Tally"]);
    expect(screen.queryByText("Transactions")).not.toBeInTheDocument();
    expect(usePLTransactions).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Taxable sales" })).toBeInTheDocument();
  });

  it("an old link to the Transactions tab opens the statement", () => {
    renderPage(`${STATEMENT}&tab=transactions&view=review`);
    expect(usePLTransactions).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Taxable sales" })).toBeInTheDocument();
  });

  it("does not open when the store does not have it", () => {
    useMonthly.mockReturnValue(ok({ report, labels: {}, transactions_enabled: false }));
    renderPage();
    expect(usePLTransactions).not.toHaveBeenCalled();
    // The statement shows instead, and its lines are plain text.
    expect(screen.getByText("Taxable sales").closest("a")).toBeNull();
  });

  it("does not open for someone who cannot read bank rows", () => {
    withPermissions(["bank_sync.read"]);
    renderPage();
    expect(usePLTransactions).not.toHaveBeenCalled();
    expect(screen.getByText("Taxable sales").closest("a")).toBeNull();
  });

  it("shows the line's rows under its name, with the way back", async () => {
    renderPage();
    expect(screen.getByRole("heading", { name: "Taxable sales" })).toBeInTheDocument();
    expect(usePLTransactions).toHaveBeenLastCalledWith(
      2026, 11, expect.objectContaining({ line: "taxable_sales", view: "all" }), true,
    );
    const sales = screen.getByText("MSB daily book, day total").closest("tr")!;
    expect(sales).toHaveTextContent("$900.00");
    expect(within(sales).getByText("Daily book")).toBeInTheDocument();
    expect(screen.getByText(/Checking ••0230/)).toBeInTheDocument();
    // No views, no pickers for another line or source.
    expect(screen.queryByRole("tab")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "P&L line" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("link", { name: "← Back to the P&L" }));
    expect(where()).toBe(STATEMENT);
    expect(screen.getByRole("link", { name: "Taxable sales" })).toBeInTheDocument();
  });

  it("names a store's own category", () => {
    useMonthly.mockReturnValue(ok({
      report, labels: { plc_1: "Ice" }, transactions_enabled: true,
    }));
    renderPage(`${STATEMENT}&line=plc_1`);
    expect(screen.getByRole("heading", { name: "Ice" })).toBeInTheDocument();
  });

  it("answers no bank row here: each links to Reconcile", () => {
    renderPage();
    const zelle = screen.getByText("ZELLE PAYMENT").closest("tr")!;
    expect(within(zelle).queryByRole("combobox")).not.toBeInTheDocument();
    expect(within(zelle).queryByRole("button")).not.toBeInTheDocument();
    const href = within(zelle).getByRole("link", { name: "See it in Reconcile" }).getAttribute("href")!;
    const [path, query] = href.split("?");
    expect(path).toBe("/bank-transactions");
    expect(Object.fromEntries(new URLSearchParams(query))).toEqual({
      tab: "reconciled", posted_from: "2026-11-10", posted_to: "2026-11-10", q: "ZELLE PAYMENT",
    });
  });

  it("lists an accepted ACH difference as its own counted row", () => {
    usePLTransactions.mockReturnValue(listOf([
      ...ROWS,
      row({
        key: "ach:4", source: "ach", day: "2026-11-09", description: "Intermex bonus",
        amount: 300, line: "mt_commission_in_bank", bucket: "income", status: "ach",
        counted: true, txn_id: 12, item_kind: "Intermex",
      }),
    ]));
    renderPage();
    const ach = screen.getByText("Intermex ACH pull, difference accepted · Intermex bonus").closest("tr")!;
    expect(ach).toHaveTextContent("$300.00");
    expect(within(ach).getByText("ACH difference")).toBeInTheDocument();
    // Not a bank row to recategorize: no category picker on it.
    expect(within(ach).queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("a statement line opens its rows", async () => {
    renderPage(STATEMENT);
    await userEvent.click(screen.getByRole("link", { name: "Taxable sales" }));
    expect(where()).toContain("line=taxable_sales");
    await waitFor(() => expect(usePLTransactions).toHaveBeenLastCalledWith(
      2026, 11, expect.objectContaining({ line: "taxable_sales", view: "all" }), true,
    ));
  });

  it("shows the store's own categories in their half and opens their rows", async () => {
    useMonthly.mockReturnValue(ok({
      report: {
        ...report, total_income: 1020, total_expenses: 75, net_profit: 945,
        custom_lines: [
          { id: 1, slug: "plc_1", name: "Ice", section: "expense", amount: 30 },
          { id: 2, slug: "plc_2", name: "Lottery commission", section: "income", amount: 120 },
        ],
      },
      labels: {}, transactions_enabled: true,
    }));
    renderPage(STATEMENT);
    const ice = screen.getByRole("link", { name: "Ice" }).closest("tr")!;
    expect(ice).toHaveTextContent("$30.00");
    // Each sits in its own half's statement.
    const [income, expenses] = screen.getAllByRole("table");
    expect(income).toHaveTextContent("Lottery commission");
    expect(expenses).toHaveTextContent("Ice");
    expect(expenses).not.toHaveTextContent("Lottery commission");
    await userEvent.click(screen.getByRole("link", { name: "Ice" }));
    expect(where()).toContain("line=plc_1");
  });

  it("adds sub-categories up under their line and opens to each", async () => {
    useMonthly.mockReturnValue(ok({
      report: {
        ...report, total_expenses: 175.36, net_profit: 724.64,
        custom_lines: [
          // Under a built-in line with its own $45 (the "other").
          { id: 3, slug: "plc_3", name: "Square", section: "expense", amount: 10.01,
            parent: "credit_card_fees", parent_name: "Credit card fees" },
          // Under a store category with nothing of its own this month.
          { id: 5, slug: "plc_5", name: "Electricity", section: "expense", amount: 100.12,
            parent: "plc_4", parent_name: "Utilities" },
          { id: 6, slug: "plc_6", name: "Water", section: "expense", amount: 20.23,
            parent: "plc_4", parent_name: "Utilities" },
        ],
      },
      labels: {}, transactions_enabled: true,
    }));
    renderPage(STATEMENT);
    const [, expenses] = screen.getAllByRole("table");
    const card = within(expenses).getByText("Credit card fees").closest("tr")!;
    expect(card).toHaveTextContent("$55.01");
    const util = within(expenses).getByText("Utilities").closest("tr")!;
    expect(util).toHaveTextContent("$120.35");
    // Each sub-category counts once: the half's total is the server's.
    expect(expenses).toHaveTextContent("$175.36");
    await userEvent.click(within(card).getByText("Credit card fees"));
    expect(within(card).getByRole("link", { name: "Square" })).toBeVisible();
    expect(within(card).getByText("Credit card fees, other")).toBeInTheDocument();
    await userEvent.click(within(util).getByText("Utilities"));
    await userEvent.click(within(util).getByRole("link", { name: "Water" }));
    expect(where()).toContain("line=plc_6");
  });

  it("accepts every suggestion of the line in one click, and only those", async () => {
    const entry = (id: number, over = {}) => row({
      key: `entry:${id}`, source: "entry", description: `Entry ${id}`, amount: 10,
      line: "cash_expenses", status: "daily", counted: true,
      item_kind: "cash_expense", entry_id: id, entry_category: "",
      suggested_slug: "pl_accounting_charges", suggested_source: "history", ...over,
    });
    usePLTransactions.mockReturnValue(listOf([
      entry(41), entry(42), entry(43, { suggested_slug: "" }),
    ], undefined, 9));
    acceptPLSuggestions.mockResolvedValue({ accepted: 2 });
    renderPage(`${STATEMENT}&line=cash_expenses`);
    await userEvent.click(screen.getByRole("button", { name: "Accept all 2 suggestions" }));
    expect(acceptPLSuggestions).toHaveBeenCalledWith(2026, 11, [41, 42]);
    expect(await screen.findByText("2 transactions categorized.")).toBeInTheDocument();
  });

  it("offers no Accept to someone who cannot edit the P&L", () => {
    withPermissions(["monthly.update"]);
    usePLTransactions.mockReturnValue(listOf([41, 42].map((id) => row({
      key: `entry:${id}`, source: "entry", amount: 10, line: "cash_expenses",
      status: "daily", counted: true, item_kind: "cash_expense",
      entry_id: id, entry_category: "", suggested_slug: "pl_accounting_charges",
    })), undefined, 2));
    renderPage();
    expect(screen.queryByRole("button", { name: /Accept/ })).not.toBeInTheDocument();
  });

  it("puts a daily expense entry on another line", async () => {
    const entry = row({
      key: "entry:41", source: "entry", description: "CPA Lopez", amount: 150,
      line: "cash_expenses", bucket: "expense", status: "daily", counted: true,
      item_kind: "cash_expense", book: "msb", entry_id: 41, entry_category: "",
    });
    usePLTransactions.mockReturnValue(listOf([entry]));
    setEntryCategory.mockResolvedValue({ entry_id: 41, entry_category: "plc_3" });
    renderPage();
    const select = screen.getByRole("combobox", { name: "P&L line for Daily book entry · CPA Lopez" });
    expect(select).toHaveValue("");
    expect(within(select).getByRole("option", { name: "Cash expenses (its own line)" }))
      .toBeInTheDocument();
    await userEvent.selectOptions(select, "plc_3");
    await waitFor(() => expect(setEntryCategory).toHaveBeenCalledWith(41, "plc_3"));
  });

  it("says why an entry could not move", async () => {
    usePLTransactions.mockReturnValue(listOf([row({
      key: "entry:41", source: "entry", description: "CPA", amount: 150,
      line: "cash_expenses", status: "daily", counted: true,
      item_kind: "cash_expense", entry_id: 41, entry_category: "",
    })]));
    setEntryCategory.mockRejectedValue(new ApiError(422, "Pick one of the store's expense lines.", null));
    renderPage();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /P&L line for/ }), "pl_accounting_charges");
    expect(await screen.findByText("Pick one of the store's expense lines.")).toBeInTheDocument();
  });

  it("suggests where an entry goes and accepts it", async () => {
    usePLTransactions.mockReturnValue(listOf([row({
      key: "entry:41", source: "entry", description: "CPA", amount: 150,
      line: "cash_expenses", status: "daily", counted: true,
      item_kind: "cash_expense", entry_id: 41, entry_category: "",
      suggested_slug: "pl_accounting_charges", suggested_source: "history",
    })], undefined, 1));
    acceptPLSuggestions.mockResolvedValue({ accepted: 1 });
    renderPage();
    const tr = screen.getByRole("combobox", { name: /P&L line for/ }).closest("tr")!;
    expect(tr).toHaveTextContent("Suggested: Professional fees");
    await userEvent.click(within(tr).getByRole("button", { name: "Accept" }));
    expect(acceptPLSuggestions).toHaveBeenCalledWith(2026, 11, [41]);
  });

  it("shows an entry's line as text to someone who cannot edit the P&L", () => {
    withPermissions(["monthly.update"]);
    usePLTransactions.mockReturnValue(listOf([row({
      key: "entry:41", source: "entry", description: "CPA", amount: 150,
      line: "accounting_charges", status: "daily", counted: true,
      item_kind: "cash_expense", entry_id: 41, entry_category: "pl_accounting_charges",
    })]));
    renderPage();
    expect(screen.queryByRole("combobox", { name: /P&L line for/ })).not.toBeInTheDocument();
    const tr = screen.getByText(/CPA/).closest("tr")!;
    expect(tr).toHaveTextContent("Professional fees");
  });

  it("shows a retry when the list fails", async () => {
    const refetch = vi.fn();
    usePLTransactions.mockReturnValue({
      data: undefined, isLoading: false, isError: true,
      error: new ApiError(500, "boom", null), refetch,
    });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(refetch).toHaveBeenCalled();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    usePLTransactions.mockReturnValue(listOf([...ROWS, row({
      key: "entry:41", source: "entry", description: "CPA", amount: 150,
      line: "cash_expenses", status: "daily", counted: true,
      item_kind: "cash_expense", entry_id: 41, entry_category: "",
      suggested_slug: "pl_accounting_charges", suggested_source: "history",
    })]));
    try {
      renderPage();
      expect(screen.getByRole("combobox", { name: /^Línea del P&L para/ })).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "← Volver al P&L" })).toBeInTheDocument();
      expect(englishLeftovers(document.body, ["plTx.", "bankCat.", "bankTxn."])).toEqual([]);
    } finally {
      setLanguage("en");
    }
  });
});
