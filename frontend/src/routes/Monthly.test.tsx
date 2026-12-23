import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Monthly from "./Monthly";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { storeNow } from "../lib/datetime";
import { englishLeftovers } from "../test/i18n";

// Monthly P&L at /monthly?year=Y&month=M.
//   - The URL month decides which report is requested; with none,
//     the page lands on the latest month the server knows of.
//   - The picker and the ← / → stepper move between months.
//   - The P&L is live from the daily books: it says how many days it
//     was built from, each line says where its figure comes from, and
//     lines at $0 are left out.
//   - Net profit shows its margin and the change on last month.
//   - A month with nothing in it points at the daily book.
//   - The store's own line names replace the shipped ones.
//   - Edit / Categories are offered only to someone who may use them.

const useMonthly = vi.fn();
const useLoggedMonths = vi.fn();

vi.mock("../api/monthly", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/monthly")>();
  return {
    ...real,
    useMonthly: (...a: unknown[]) => useMonthly(...a),
    useLoggedMonths: (...a: unknown[]) => useLoggedMonths(...a),
    // Date ranges have their own test (Monthly.range.test.tsx).
    useMonthlyRange: () => ({ data: undefined, isLoading: false, isError: false }),
  };
});

const report = {
  id: 1, store_id: 1, year: 2020, month: 3,
  taxable_sales: 1000, non_taxable: 0, boost_mobile: 55.5,
  check_cashing_fees: 0, money_order_fees: 0,
  cash_purchases: 0, check_purchases: 0, cash_payroll: 0, check_payroll: 0,
  irs_payroll_tax: 0, texas_workforce: 0, other_expense_1: 42,
  borrowed_money_return: 0, profit_distributed: 0, taken_out: 0, notes: "Audit pending",
  total_income: 1055.5, total_expenses: 42, net_profit: 1013.5,
  cash_carry_forward: 200, bank_locked: [], daily_fed: ["taxable_sales"],
  days_entered: 12, saved: true, money_order_count: 0, money_order_charges: 0,
};

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.pathname + loc.search}</div>;
}

function renderPage(url = "/monthly?year=2020&month=3") {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Monthly />
      <Where />
    </MemoryRouter>,
  );
}

function ok(data: unknown) {
  return { data, isLoading: false, isError: false, refetch: vi.fn() };
}

/** The KPI tile whose label is `label`. */
const kpi = (label: string) =>
  screen.getAllByText(label).find((el) => el.closest(".ds-kpi-card"))!
    .closest(".ds-kpi-card") as HTMLElement;

/** The statement row for one line. */
const lineRow = (name: string) => screen.getByText(name).closest("tr")!;

describe("Monthly P&L", () => {
  beforeEach(() => {
    useMonthly.mockReset();
    useLoggedMonths.mockReset();
    useMonthly.mockReturnValue(ok({ report, labels: {} }));
    useLoggedMonths.mockReturnValue(ok({ months: [{ year: 2020, month: 3 }] }));
  });

  it("requests the month named in the URL and shows its totals", () => {
    renderPage();
    expect(useMonthly).toHaveBeenCalledWith(2020, 3);
    expect(kpi("Total income")).toHaveTextContent("$1,055.50");
    expect(kpi("Total expenses")).toHaveTextContent("$42.00");
    expect(kpi("Net profit")).toHaveTextContent("$1,013.50");
    expect(kpi("Cash carry forward")).toHaveTextContent("$200.00");
    expect(lineRow("Boost Mobile")).toHaveTextContent("$55.50");
    expect(screen.getByText("Audit pending")).toBeInTheDocument();
  });

  it("says it is live and how many days it was built from", () => {
    renderPage();
    expect(screen.getByText("Live")).toBeInTheDocument();
    expect(screen.getByText(/Built from 12 days entered in the daily books/))
      .toBeInTheDocument();
  });

  it("tells an unsaved month where the remaining lines go", () => {
    useMonthly.mockReturnValue(ok({
      report: { ...report, id: null, saved: false, days_entered: 1 }, labels: {},
    }));
    renderPage();
    expect(screen.getByText(/Built from 1 day entered/)).toBeInTheDocument();
    // The explanation waits behind the (i).
    expect(screen.queryByText(/added under Edit/)).not.toBeInTheDocument();
    fireEvent.click(within(screen.getByText(/Built from 1 day entered/)).getByRole("button", { name: "More info" }));
    expect(screen.getByRole("tooltip")).toHaveTextContent(/added under Edit/);
  });

  it("marks each line with where its figure comes from", () => {
    useMonthly.mockReturnValue(ok({
      report: {
        ...report, credit_card_fees: 30, return_check_gl: 12,
        bank_locked: ["credit_card_fees"],
      },
      labels: {},
    }));
    renderPage();
    expect(within(lineRow("Taxable sales")).getByText("Daily book")).toBeInTheDocument();
    expect(within(lineRow("Credit card fees")).getByText("Bank")).toBeInTheDocument();
    expect(within(lineRow("Returned check gain/loss")).getByText("Return checks"))
      .toBeInTheDocument();
    expect(within(lineRow("Boost Mobile")).getByText("Typed")).toBeInTheDocument();
  });

  it("leaves out lines at $0 and says how many", () => {
    renderPage();
    expect(screen.queryByText("Non-taxable")).not.toBeInTheDocument();
    expect(screen.queryByText("Cash purchases")).not.toBeInTheDocument();
    const footnotes = screen.getAllByText((_, el) =>
      el?.tagName === "P" && /lines? at \$0 not shown/.test(el.textContent ?? ""));
    expect(footnotes).toHaveLength(2);
  });

  it("shows money order fees net of the company charges", () => {
    useMonthly.mockReturnValue(ok({
      report: {
        ...report, money_order_fees: 30.4, money_order_count: 12,
        money_order_charges: 3.6, daily_fed: ["money_order_fees"],
      },
      labels: {},
    }));
    renderPage();
    const row = lineRow("Money order fees");
    expect(row).toHaveTextContent("$30.40");
    expect(row).toHaveTextContent("After $3.60 company charges on 12 money orders");
  });

  it("shows the profit margin and the change on last month", () => {
    useMonthly.mockImplementation((_y: number, m: number) => ok({
      report: m === 3 ? report : { ...report, month: 2, net_profit: 800, total_income: 900, total_expenses: 100 },
      labels: {},
    }));
    renderPage();
    expect(useMonthly).toHaveBeenCalledWith(2020, 2);
    const net = kpi("Net profit");
    expect(net).toHaveTextContent("96% of income");
    expect(net).toHaveTextContent("▲ $214 vs Feb");
  });

  it("lists over/short under Income, from the daily book", () => {
    useMonthly.mockReturnValue(ok({
      report: {
        ...report, over_short: 37.25, daily_fed: ["taxable_sales", "over_short"],
        total_income: 1092.75,
      },
      labels: {},
    }));
    renderPage();
    const row = lineRow("Over / short");
    expect(row).toHaveTextContent("$37.25");
    expect(within(row).getByText("Daily book")).toBeInTheDocument();
    const income = screen.getByRole("heading", { name: "Income" })
      .closest("section")!;
    expect(within(income).getByText("Over / short")).toBeInTheDocument();
    const expenses = screen.getByRole("heading", { name: "Expenses" })
      .closest("section")!;
    expect(within(expenses).queryByText("Over / short")).not.toBeInTheDocument();
  });

  const checks = {
    returned: 700, returned_count: 3, paid_back: 250, fees: 25,
    written_off: 0, owed: 450, owed_count: 2,
  };

  it("opens the Returned checks line to what came back, was paid and is owed", async () => {
    useMonthly.mockReturnValue(ok({
      report: { ...report, return_check_gl: 75, returned_checks: { ...checks, written_off: 100 } },
      labels: {},
    }));
    renderPage();
    const line = lineRow("Returned check gain/loss");
    expect(line).toHaveTextContent("$75.00");
    await userEvent.click(within(line).getByText("Returned check gain/loss"));
    for (const [label, amount] of [
      ["Came back (3 checks)", "$700.00"], ["Paid back by customers", "$250.00"],
      ["Still owed (2 checks)", "$450.00"], ["Written off (loss or fraud)", "$100.00"],
      ["Fees collected", "-$25.00"],
    ]) {
      expect(within(line).getByText(label).closest("li")).toHaveTextContent(amount);
    }
    expect(within(line).getByRole("link", { name: "Open returned checks" }))
      .toHaveAttribute("href", "/return-checks");
  });

  it("a person's own figure on the line is shown as theirs, not opened", () => {
    useMonthly.mockReturnValue(ok({
      report: {
        ...report, return_check_gl: 40, returned_checks: { ...checks, written_off: 100 },
        own_lines: ["return_check_gl"],
        auto_figures: [{ line: "return_check_gl", amount: 75, source: "returns" }],
      },
      labels: {},
    }));
    renderPage();
    const line = lineRow("Returned check gain/loss");
    expect(line).toHaveTextContent("$40.00");
    expect(line).toHaveTextContent("$75.00");
    expect(within(line).queryByText("Paid back by customers")).not.toBeInTheDocument();
  });

  it("shows the Returned checks line at $0 while a check is out", () => {
    useMonthly.mockReturnValue(ok({
      report: { ...report, return_check_gl: 0, returned_checks: { ...checks, fees: 0 } },
      labels: {},
    }));
    renderPage();
    expect(lineRow("Returned check gain/loss")).toHaveTextContent("$0.00");
  });

  it("shows the store's own names for its lines", () => {
    useMonthly.mockReturnValue(ok({
      report, labels: { other_expense_1: "Bank Fee", boost_mobile: "Top-ups" },
    }));
    renderPage();
    expect(lineRow("Bank Fee")).toHaveTextContent("$42.00");
    expect(screen.getByText("Top-ups")).toBeInTheDocument();
    expect(screen.queryByText("Other expense 1")).not.toBeInTheDocument();
    expect(screen.queryByText("Boost Mobile")).not.toBeInTheDocument();
  });

  it("points a month with nothing in it at the daily book", () => {
    useMonthly.mockReturnValue(ok({ report: null, labels: {} }));
    renderPage();
    expect(screen.getByText("Nothing recorded for Mar 2020 yet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the daily book" }))
      .toHaveAttribute("href", "/daily");
    expect(screen.queryByText("Total income")).not.toBeInTheDocument();
  });

  it("lands on the latest month the server knows of when the URL names none", () => {
    useLoggedMonths.mockReturnValue(ok({
      months: [{ year: 2019, month: 11 }, { year: 2018, month: 2 }],
    }));
    renderPage("/monthly");
    expect(screen.getByTestId("where")).toHaveTextContent("year=2019");
    expect(screen.getByTestId("where")).toHaveTextContent("month=11");
  });

  it("opens this month from the period picker", async () => {
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: /^Period: Mar 1, 2020/ }));
    await userEvent.click(screen.getByRole("button", { name: "This month" }));
    const now = storeNow();
    expect(screen.getByTestId("where")).toHaveTextContent(
      `year=${now.getFullYear()}&month=${now.getMonth() + 1}`,
    );
  });

  it("steps a month back and forward with the arrows", async () => {
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Previous month" }));
    expect(screen.getByTestId("where")).toHaveTextContent("year=2020&month=2");
    await userEvent.click(screen.getByRole("button", { name: "Next month" }));
    await userEvent.click(screen.getByRole("button", { name: "Next month" }));
    expect(screen.getByTestId("where")).toHaveTextContent("year=2020&month=4");
  });

  it("shows a retryable error when the report fails to load", async () => {
    const refetch = vi.fn();
    useMonthly.mockReturnValue({
      data: undefined, isLoading: false, isError: true,
      error: new ApiError(500, "P&L unavailable", null), refetch,
    });
    renderPage();
    expect(screen.getByText("P&L unavailable")).toBeInTheDocument();
    expect(screen.queryByText(/Nothing recorded/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /retry|try again/i }));
    expect(refetch).toHaveBeenCalled();
  });

  it("offers Edit and Categories to someone who may update the P&L", () => {
    renderPage();
    expect(screen.getByRole("link", { name: "Edit" }))
      .toHaveAttribute("href", "/monthly/edit?year=2020&month=3");
    expect(screen.getByRole("link", { name: "Categories" }))
      .toHaveAttribute("href", "/account/categories");
  });

  it("hides Edit and Categories from a read-only viewer", () => {
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee", permissions: ["monthly.read"],
    });
    renderPage();
    expect(kpi("Total income")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Categories" })).not.toBeInTheDocument();
    // No daily book access either: the empty state's link would hide too.
  });
});

describe("Groups and money taken out", () => {
  const show = (over: object, labels: Record<string, string> = {}) => {
    useMonthly.mockReturnValue(ok({ report: { ...report, ...over }, labels }));
    renderPage();
  };

  it("reads the lines of a group as one row, opened to each", async () => {
    show({
      cash_payroll: 700, check_payroll: 300.5, irs_payroll_tax: 99.5,
      other_expense_1: 0, daily_fed: ["cash_payroll", "check_payroll"],
      total_expenses: 1100,
    });
    const row = lineRow("Payroll");
    expect(row).toHaveTextContent("$1,100.00");
    expect(screen.queryByText("Cash payroll")).not.toBeVisible();
    await userEvent.click(within(row).getByText("Payroll"));
    expect(screen.getByText("Cash payroll").closest("li")).toHaveTextContent("$700.00");
    expect(screen.getByText("Check payroll").closest("li")).toHaveTextContent("$300.50");
    expect(screen.getByText("IRS payroll tax").closest("li")).toHaveTextContent("$99.50");
  });

  it("shows a group with one line as that line", () => {
    show({ check_purchases: 80, other_expense_1: 0, total_expenses: 80 });
    expect(lineRow("Check purchases")).toHaveTextContent("$80.00");
    expect(screen.queryByText("Purchases")).not.toBeInTheDocument();
  });

  it("puts money taken out below net profit, not in the expenses", () => {
    show({ profit_distributed: 500, borrowed_money_return: 13.5, taken_out: 513.5 });
    const box = screen.getByRole("heading", { name: "Taken out" }).closest("section")!;
    expect(within(box).getByText("Profit distributed").closest("tr")).toHaveTextContent("$500.00");
    expect(within(box).getByText("Borrowed money return").closest("tr")).toHaveTextContent("$13.50");
    expect(within(box).getByText("Left in the business").closest("tr")).toHaveTextContent("$500.00");
    const expenses = screen.getByRole("heading", { name: "Expenses" }).closest("section")!;
    expect(within(expenses).queryByText("Profit distributed")).not.toBeInTheDocument();
  });

  it("says nothing about taking out in a month with none", () => {
    show({});
    expect(screen.queryByText("Taken out")).not.toBeInTheDocument();
  });
});

describe("Monthly P&L in Spanish", () => {
  beforeEach(() => {
    useMonthly.mockReset();
    useLoggedMonths.mockReset();
    useLoggedMonths.mockReturnValue(ok({ months: [{ year: 2020, month: 3 }] }));
  });

  it("reads in Spanish, lines and sources included", () => {
    useMonthly.mockReturnValue(ok({
      report: { ...report, saved: false },
      // The server sends the shipped English name for a line the store
      // never renamed: it is shown in Spanish, not as sent.
      labels: { taxable_sales: "Taxable sales" },
    }));
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: "P&L mensual" })).toBeInTheDocument();
    expect(kpi("Total de ingresos")).toHaveTextContent("$1,055.50");
    expect(kpi("Ganancia neta")).toHaveTextContent("de los ingresos");
    expect(kpi("Efectivo que pasa al siguiente mes")).toHaveTextContent("$200.00");
    expect(within(lineRow("Ventas gravables")).getByText("Libro diario")).toBeInTheDocument();
    expect(within(lineRow("Boost Mobile")).getByText("Escrito a mano")).toBeInTheDocument();
    expect(screen.getByText(/Hecho con 12 días registrados/)).toBeInTheDocument();
    expect(screen.queryByText(/se agregan en Editar/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Ingresos" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Categorías" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["pl."])).toEqual([]);
  });

  it("keeps a name the store typed exactly as typed", () => {
    useMonthly.mockReturnValue(ok({
      report, labels: { other_expense_1: "Bank Fee" },
    }));
    setLanguage("es");
    renderPage();
    expect(lineRow("Bank Fee")).toHaveTextContent("$42.00");
    expect(screen.queryByText("Otro gasto 1")).not.toBeInTheDocument();
  });

  it("says an empty month in Spanish", () => {
    useMonthly.mockReturnValue(ok({ report: null, labels: {} }));
    setLanguage("es");
    renderPage();
    expect(screen.getByText(/Todavía no hay nada registrado en mar 2020/i))
      .toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Abrir el libro diario" }))
      .toHaveAttribute("href", "/daily");
    expect(screen.getByRole("button", { name: /^Período:/ })).toBeInTheDocument();
  });
});

describe("Days nobody counted", () => {
  it("are named, each linking to its day", () => {
    useLoggedMonths.mockReturnValue(ok({ months: [{ year: 2020, month: 3 }] }));
    useMonthly.mockReturnValue(ok({
      report: { ...report, uncounted_days: ["2020-03-04", "2020-03-09"] },
      labels: {},
    }));
    renderPage();
    const note = screen.getByText(/The cash was not counted on 2 days/);
    const links = within(note).getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual([
      "/daily/edit?date=2020-03-04", "/daily/edit?date=2020-03-09",
    ]);
  });

  it("are not mentioned when every day was counted", () => {
    useLoggedMonths.mockReturnValue(ok({ months: [{ year: 2020, month: 3 }] }));
    useMonthly.mockReturnValue(ok({ report: { ...report, uncounted_days: [] }, labels: {} }));
    renderPage();
    expect(screen.queryByText(/not counted on/)).not.toBeInTheDocument();
  });
});
