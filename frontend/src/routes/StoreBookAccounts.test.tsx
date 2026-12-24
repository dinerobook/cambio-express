import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import StoreBookAccounts from "./StoreBookAccounts";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
import { englishLeftovers } from "../test/i18n";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { tipText } from "../test/tips";
import { seedTypesQuery } from "../test/departmentTypes";

// The chart of accounts: which daily book line each register
// department's sales go to.
//   - every row says where the department goes and what its latest
//     figure becomes on that line (the page's one rule, made visible);
//   - a choice is not saved until Save, and only changed rows are sent;
//   - a person says In, Out or Don't show, never a plus or minus;
//   - a department nobody has answered for comes first, with In, Out
//     and Don't show (owner, 2026-12-23);
//   - a store without the register feed is told so, not shown an error.

const fetchAccounts = vi.fn();
const saveStoreBookAccounts = vi.fn();
const addStoreBookLine = vi.fn();
const updateStoreBookLine = vi.fn();
const deleteStoreBookLine = vi.fn();
const takeStarterLines = vi.fn();
let starters: unknown[] = [];
let missingNumbers: unknown[] = [];

vi.mock("../api/dayclose", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/dayclose")>()),
  useDepartmentTypes: () => seedTypesQuery(),
  useMissingDepartmentNumbers: () => ({ data: { numbers: missingNumbers } }),
}));

// The real hook's cache key, fed by `fetchAccounts`, so what the page
// stores after a save is what it then renders.
vi.mock("../api/storebook", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/storebook")>()),
  useStoreBookAccounts: () => useQuery({
    queryKey: ["storebook", "accounts", 1],
    queryFn: () => fetchAccounts(),
    retry: false,
  }),
  saveStoreBookAccounts: (...a: unknown[]) => saveStoreBookAccounts(...a),
  addStoreBookLine: (...a: unknown[]) => addStoreBookLine(...a),
  updateStoreBookLine: (...a: unknown[]) => updateStoreBookLine(...a),
  deleteStoreBookLine: (...a: unknown[]) => deleteStoreBookLine(...a),
  useStarterLines: () => ({
    data: { rows: starters }, isLoading: false, isError: false, refetch: vi.fn(),
  }),
  takeStarterLines: (...a: unknown[]) => takeStarterLines(...a),
}));

const LAYOUT = [
  {
    column: "sales", label: "In",
    sections: [
      { key: "sales", label: "Sales", fields: [
        { key: "taxable_sales", label: "Taxable" },
        { key: "non_taxable_sales", label: "Non tax" },
        { key: "gross_sales", label: "Gross sales" },
        { key: "sales_tax", label: "Sales tax" },
      ] },
      { key: "lottery", label: "Lottery", fields: [
        { key: "lottery_sales", label: "Lottery sales" },
        { key: "lotto_sales", label: "Lotto sales" },
      ] },
      { key: "fuel_sales", label: "Fuel sales", fields: [
        { key: "fuel_amount", label: "Fuel sales", gallons_field: "fuel_gallons" },
      ] },
    ],
  },
  {
    column: "tenders", label: "Out",
    sections: [
      { key: "lotto_po", label: "Lotto PO", fields: [
        { key: "lotto_paid_out", label: "Lotto / lottery PO" },
      ] },
      { key: "cards", label: "Cards", fields: [{ key: "cards", label: "Cards" }] },
      { key: "paid_out", label: "Paid out", fields: [
        { key: "paid_out_expenses", label: "Expenses" },
        { key: "paid_out_purchases", label: "Purchases" },
      ] },
    ],
  },
];

function dept(over: Record<string, unknown>) {
  return {
    department_id: 0, name: "", pos_codes: [], department_type: "merchandise",
    is_active: true, line: "merchandise", effect: 1,
    default_line: "merchandise", default_effect: 1, is_default: true,
    last_amount_cents: null,
    discount_line: null, refund_line: null,
    last_discount_cents: null, last_refund_cents: null, waiting: false,
    ...over,
  };
}

const GROCERY = dept({
  department_id: 1, name: "Grocery", pos_codes: ["28"], last_amount_cents: 50_000,
});
const PAID_OUT = dept({
  department_id: 2, name: "Lottery Paid Out", pos_codes: ["6"],
  department_type: "lottery_cash", line: "lotto_paid_out", effect: -1,
  default_line: "lotto_paid_out", default_effect: -1,
  last_amount_cents: -12_000,
});
const LOTTO = dept({
  department_id: 3, name: "Lotto Paid In", pos_codes: ["36"],
  department_type: "lotto_sell", line: "lotto_sales",
  default_line: "lotto_sales", last_amount_cents: 8_000,
});
const PHONE = dept({
  department_id: 4, name: "Phone cards", pos_codes: ["50", "51"],
  department_type: "service", line: "none", default_line: "none", waiting: true,
  last_amount_cents: 1_500,
});
const FUEL = dept({
  department_id: 5, name: "Fuel 1", pos_codes: ["1024"],
  department_type: "fuel", line: "fuel_amount", default_line: "fuel_amount",
});

/** The Lines tab's rows: every field of a layout, as the server sends. */
function linesOf(layout: typeof LAYOUT, over: Record<string, Record<string, unknown>> = {}) {
  return layout.flatMap((column) => column.sections.flatMap((section) =>
    section.fields.map((f) => ({
      key: f.key, name: f.label, section: section.key, column: column.column,
      custom: section.key === "store_lines", hidden: false, in_use: true,
      always_on: false, in_total: true, type_key: null, type_payout: false,
      code: f.key.startsWith("line:")
        ? f.label.toUpperCase().replace(/[^A-Z0-9]+/g, "_") : f.key.toUpperCase(),
      category: column.column === "tenders" ? "tender" : "revenue",
      source: "entry", formula: null, carry_from: null, used_by: null,
      ...over[f.key],
    }))));
}

// The register's payment type numbers: 1, 3 and 4 placed by the
// store, 8 never placed.
const PAYMENTS = [
  {
    code: "1", name: "", place: "cash",
    last_date: "2026-09-14", last_amount_cents: 192_681,
  },
  {
    code: "3", name: "", place: "card",
    last_date: "2026-09-14", last_amount_cents: 63_390,
  },
  {
    code: "4", name: "Debit", place: "card",
    last_date: "2026-09-14", last_amount_cents: 59_458,
  },
  {
    code: "8", name: "", place: null,
    last_date: "2026-09-14", last_amount_cents: 732,
  },
];

function page(over: Record<string, unknown> = {}) {
  return {
    layout: LAYOUT,
    lines: linesOf(LAYOUT),
    targets: [
      "taxable_sales", "non_taxable_sales", "sales_tax", "lottery_sales",
      "lotto_sales", "fuel_amount", "lotto_paid_out", "cards",
      "paid_out_expenses", "paid_out_purchases",
    ],
    departments: [GROCERY, PAID_OUT, LOTTO, PHONE, FUEL],
    fixed: [
      { line: "sales_tax", source: "tax_collected", detail: "" },
      { line: "cards", source: "payment_types", detail: "3, 4" },
    ],
    last_close: {
      date: "2026-09-14", ready: true, problem: "",
      values: { sales_tax: 4_100, cards: 55_000 }, counts: {},
    },
    payment_types: PAYMENTS,
    ...over,
  };
}

function renderPage(path = "/account/chart-of-accounts") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <MemoryRouter initialEntries={[path]}>
      <QueryClientProvider client={qc}>
        <ToastProvider>
          <StoreBookAccounts />
        </ToastProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

/** The list row of one department. */
async function row(name: string) {
  const cell = await screen.findByText(name);
  return within(cell.closest("li") as HTMLElement);
}

beforeEach(() => {
  fetchAccounts.mockReset().mockResolvedValue(page());
  saveStoreBookAccounts.mockReset();
  addStoreBookLine.mockReset();
  updateStoreBookLine.mockReset();
  deleteStoreBookLine.mockReset();
  takeStarterLines.mockReset();
  starters = [];
  missingNumbers = [];
});
afterEach(() => setLanguage("en"));

describe("Chart of accounts", () => {
  it("shows where each department goes and what that puts on the line", async () => {
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    expect(paidOut.getByText("No. 6 · Lottery")).toBeInTheDocument();
    expect(
      paidOut.getByLabelText("Where Lottery Paid Out shows on the Daily book"),
    ).toHaveValue("out");
    // Which line that is, by name, under its figure.
    expect(paidOut.getByText("Lotto / lottery PO", { selector: "span" })).toBeInTheDocument();
    // The register sent -120.00; subtracted, the line holds +120.00.
    expect(paidOut.getByText("-$120.00")).toBeInTheDocument();
    expect(paidOut.getByText("+$120.00")).toBeInTheDocument();
    // In or Out says it all: no second question about adding.
    expect(screen.queryByRole("button", { name: /Subtract|^\+? ?Add$/ })).not.toBeInTheDocument();

    // Merchandise stays in the tax report split.
    const grocery = await row("Grocery");
    expect(grocery.getByText("Taxable / Non tax")).toBeInTheDocument();

    const phone = await row("Phone cards");
    expect(phone.getByText("No. 50, 51 · Service")).toBeInTheDocument();
    expect(phone.getByText("Waiting for you")).toBeInTheDocument();
    expect(phone.getByText("Not said yet")).toBeInTheDocument();

    // Sold nothing on the latest close: no figure to show.
    const fuel = await row("Fuel 1");
    expect(fuel.queryByText(/\$/)).not.toBeInTheDocument();
  });

  it("asks only In, Out or Don't show", async () => {
    renderPage();
    for (const [name, value] of [
      // Counted in Taxable / Non tax: no line of its own.
      ["Grocery", "none"], ["Lottery Paid Out", "out"], ["Fuel 1", "in"],
    ]) {
      const select = (await row(name)).getByLabelText(`Where ${name} shows on the Daily book`);
      expect(within(select).getAllByRole("option").map((o) => o.textContent))
        .toEqual(["In", "Out", "Don't show"]);
      expect(select).toHaveValue(value);
    }
  });

  it("store goods stay counted in Taxable / Non tax when they are not shown", async () => {
    fetchAccounts.mockResolvedValue(page({
      departments: [{ ...GROCERY, name: "Beer", line: "line:9", is_default: false }],
    }));
    saveStoreBookAccounts.mockResolvedValue(page());
    renderPage();
    const beer = await row("Beer");
    await userEvent.selectOptions(
      beer.getByLabelText("Where Beer shows on the Daily book"), "none",
    );
    expect(beer.getByText("Taxable / Non tax")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0].departments[0])
      .toMatchObject({ department_id: 1, line: "merchandise" });
  });

  it("gas put back in In goes to the sheet's own Fuel sales", async () => {
    fetchAccounts.mockResolvedValue(page({
      departments: [{ ...FUEL, line: "none", is_default: false }],
    }));
    renderPage();
    const fuel = await row("Fuel 1");
    await userEvent.selectOptions(
      fuel.getByLabelText("Where Fuel 1 shows on the Daily book"), "in",
    );
    expect(fuel.getByText("Fuel sales", { selector: "span" })).toBeInTheDocument();
    expect(fuel.queryByText("Changed")).not.toBeInTheDocument();
  });

  it("marks a changed row and saves only that row", async () => {
    saveStoreBookAccounts.mockResolvedValue(page({
      departments: [
        GROCERY, { ...PAID_OUT, line: "line:9", effect: 1, is_default: false },
        LOTTO, PHONE, FUEL,
      ],
    }));
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();

    await userEvent.selectOptions(
      paidOut.getByLabelText("Where Lottery Paid Out shows on the Daily book"), "in",
    );
    // Added, the register's minus stays a minus on the line.
    expect(paidOut.getAllByText("-$120.00")).toHaveLength(2);
    expect(paidOut.getByText("Changed")).toBeInTheDocument();
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ departments: [
      {
      department_id: 2, line: "in", effect: 1,
      discount_line: null, refund_line: null,
    },
    ] });
    expect(await screen.findByText("Chart of accounts saved.")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByText("Unsaved changes")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
  });

  it("a department put on no line has no plus or minus and is sent as plain", async () => {
    saveStoreBookAccounts.mockResolvedValue(page());
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    await userEvent.selectOptions(
      paidOut.getByLabelText("Where Lottery Paid Out shows on the Daily book"), "none",
    );
    expect(paidOut.getByText("Not shown")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ departments: [
      {
      department_id: 2, line: "none", effect: 1,
      discount_line: null, refund_line: null,
    },
    ] });
  });

  it("changing to In and back keeps the line it was on", async () => {
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    const select = paidOut.getByLabelText("Where Lottery Paid Out shows on the Daily book");
    await userEvent.selectOptions(select, "in");
    // A line of its own, added: the register's minus stays a minus.
    expect(paidOut.getAllByText("-$120.00")).toHaveLength(2);
    expect(paidOut.getAllByText("Lottery Paid Out")).toHaveLength(2);
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    await userEvent.selectOptions(select, "out");
    expect(paidOut.getByText("Lotto / lottery PO", { selector: "span" })).toBeInTheDocument();
    expect(screen.queryByText("Unsaved changes")).not.toBeInTheDocument();
  });

  it("Reset puts a changed department back on what its type says", async () => {
    fetchAccounts.mockResolvedValue(page({
      departments: [
        GROCERY, PAID_OUT,
        { ...LOTTO, line: "lottery_sales", is_default: false },
        PHONE, FUEL,
      ],
    }));
    saveStoreBookAccounts.mockResolvedValue(page());
    renderPage();
    const lotto = await row("Lotto Paid In");
    expect(lotto.getByText("Changed")).toBeInTheDocument();
    await userEvent.click(lotto.getByRole("button", {
      name: "Put Lotto Paid In back on what its type says",
    }));
    expect(lotto.getByLabelText("Where Lotto Paid In shows on the Daily book"))
      .toHaveValue("in");
    expect(lotto.getByText("Lottery · Lotto sales", { selector: "span" })).toBeInTheDocument();
    expect(lotto.queryByText("Changed")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ departments: [
      {
      department_id: 3, line: null, effect: 1,
      discount_line: null, refund_line: null,
    },
    ] });
  });

  it.each([
    ["In", "in", 1, "+$15.00"], ["Out", "out", -1, "-$15.00"],
    ["Don't show", "none", 1, "Not shown"],
  ])("asks where a new department shows, first in the list: %s", async (
    label, line, effect, result,
  ) => {
    saveStoreBookAccounts.mockResolvedValue(page({ departments: [GROCERY] }));
    renderPage();
    const phone = await row("Phone cards");
    const list = screen.getByText("Phone cards").closest("ul") as HTMLElement;
    expect(within(list).getAllByRole("listitem")[0]).toHaveTextContent("Phone cards");
    const ask = within(phone.getByRole("group", {
      name: "Where Phone cards shows on the Daily book",
    }));
    for (const b of ask.getAllByRole("button")) expect(b).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(ask.getByRole("button", { name: label }));
    expect(ask.getByRole("button", { name: label })).toHaveAttribute("aria-pressed", "true");
    expect(phone.getByText(result)).toBeInTheDocument();
    // Its mark is swapped, not taken off: the rows below stay put.
    expect(phone.queryByText("Waiting for you")).not.toBeInTheDocument();
    expect(phone.getByText("Answered, not saved yet")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ departments: [{
      department_id: 4, line, effect, discount_line: null, refund_line: null,
    }] });
  });

  it("Discard drops what was not saved", async () => {
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    const select = paidOut.getByLabelText("Where Lottery Paid Out shows on the Daily book");
    await userEvent.selectOptions(select, "in");
    await userEvent.click(screen.getByRole("button", { name: "Discard changes" }));
    expect(select).toHaveValue("out");
    expect(screen.queryByText("Unsaved changes")).not.toBeInTheDocument();
    expect(saveStoreBookAccounts).not.toHaveBeenCalled();
  });

  it("keeps the choices and says why when the save fails", async () => {
    saveStoreBookAccounts.mockRejectedValue(
      new ApiError(422, "Unknown daily book line 'x'.", {}),
    );
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    const select = paidOut.getByLabelText("Where Lottery Paid Out shows on the Daily book");
    await userEvent.selectOptions(select, "in");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Unknown daily book line 'x'.")).toBeInTheDocument();
    expect(select).toHaveValue("in");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
  });

  it("search and Show narrow the list", async () => {
    renderPage();
    await row("Grocery");
    await userEvent.type(screen.getByLabelText("Search departments"), "lott");
    expect(screen.queryByText("Grocery")).not.toBeInTheDocument();
    expect(screen.getByText("Lottery Paid Out")).toBeInTheDocument();
    expect(screen.getByText("Lotto Paid In")).toBeInTheDocument();
    // A register number finds its department too.
    await userEvent.clear(screen.getByLabelText("Search departments"));
    await userEvent.type(screen.getByLabelText("Search departments"), "1024");
    expect(screen.getByText("Fuel 1")).toBeInTheDocument();
    expect(screen.queryByText("Lottery Paid Out")).not.toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("Search departments"));

    await userEvent.selectOptions(screen.getByLabelText("Show"), "waiting");
    expect(screen.getByText("Phone cards")).toBeInTheDocument();
    expect(screen.queryByText("Grocery")).not.toBeInTheDocument();

    // It waits for an answer: not one somebody said not to show.
    await userEvent.selectOptions(screen.getByLabelText("Show"), "none");
    expect(screen.queryByText("Phone cards")).not.toBeInTheDocument();
    // Goods have no line of their own.
    expect(screen.getByText("Grocery")).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText("Show"), "changed");
    expect(screen.getByText("No department matches.")).toBeInTheDocument();
  });

  it("lists what the register fills itself, with the latest figures", async () => {
    renderPage();
    const fixed = within(
      (await screen.findByText("Filled by the register itself"))
        .closest("details") as HTMLElement,
    );
    expect(fixed.getByText("Payment types 3, 4")).toBeInTheDocument();
    expect(fixed.getByText("$550.00")).toBeInTheDocument();
    expect(fixed.getByText("Tax the register collected")).toBeInTheDocument();
    expect(fixed.getByText("$41.00")).toBeInTheDocument();
  });

  it("says when the latest close cannot be worked out with these choices", async () => {
    fetchAccounts.mockResolvedValue(page({
      last_close: {
        date: "2026-09-14", ready: false, problem: "tax_split",
        values: {}, counts: {},
      },
    }));
    renderPage();
    expect(await screen.findByText(/the latest close cannot be worked out/))
      .toBeInTheDocument();
  });

  it("works before the first day close arrives", async () => {
    fetchAccounts.mockResolvedValue(page({
      last_close: null,
      departments: [{ ...PAID_OUT, last_amount_cents: null }],
    }));
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    expect(screen.getByText(/No day close has arrived/)).toBeInTheDocument();
    expect(paidOut.queryByText(/\$/)).not.toBeInTheDocument();
    expect(paidOut.getByLabelText("Where Lottery Paid Out shows on the Daily book")).toHaveValue("out");
  });

  it("says what is left to do, one step at a time", async () => {
    missingNumbers = [{ code: "77" }];
    renderPage();
    const steps = within(
      (await screen.findByRole("heading", { name: "What is left to do" }))
        .closest("section") as HTMLElement,
    );
    expect(steps.getByText("1 department on your register is not set up here.")).toBeInTheDocument();
    expect(steps.getByRole("link", { name: "Set up departments" }))
      .toHaveAttribute("href", "/account/departments");
    // Phone cards only: nobody said where it goes.
    expect(steps.getByText("1 department waits for you: In, Out or don't show.")).toBeInTheDocument();
    expect(steps.getByText(/^1 way of paying has no place yet/)).toBeInTheDocument();
    // One bright button: the step to do now.
    expect(steps.getByRole("link", { name: "Set up departments" }).className)
      .toMatch(/primary/);
    expect(steps.getByRole("button", { name: "Set up payment types" }).className)
      .not.toMatch(/primary/);
    await userEvent.click(steps.getByRole("button", { name: "Show them" }));
    expect(screen.getByLabelText("Show")).toHaveValue("waiting");
    expect(screen.queryByText("Grocery")).not.toBeInTheDocument();
    await userEvent.click(steps.getByRole("button", { name: "Set up payment types" }));
    expect(await screen.findByRole("tab", { name: "Payment types", selected: true }))
      .toBeInTheDocument();
  });

  it("says which ready-made line the register sells", async () => {
    starters = [
      { id: 5, level: "more", name: "Phone cards sold", column: "sales", category: "liability", type_key: PHONE.department_type, note: "", have: false },
      { id: 6, level: "basic", name: "Bank deposit", column: "tenders", category: "asset", type_key: null, note: "", have: false },
    ];
    takeStarterLines.mockResolvedValue(page({ departments: [GROCERY] }));
    renderPage("/account/chart-of-accounts?tab=lines");
    await userEvent.click(await screen.findByRole("button", { name: "Add ready-made lines" }));
    const dialog = within(await screen.findByRole("dialog"));
    // It says which department is waiting, on that line only.
    expect(dialog.getAllByText(/^Your register sells this:/)).toHaveLength(1);
    const phone = dialog.getByRole("checkbox", { name: /Phone cards sold.*Your register sells this: Phone cards/ });
    expect(phone).not.toBeChecked();
    await userEvent.click(phone);
    await userEvent.click(dialog.getByRole("button", { name: "Add 1 line" }));
    await waitFor(() => expect(takeStarterLines).toHaveBeenCalledWith([5]));
    expect(await screen.findByText("1 line added to the daily book.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("says so when nothing is left; a No line somebody chose is an answer", async () => {
    fetchAccounts.mockResolvedValue(page({
      departments: [GROCERY, { ...LOTTO, line: "none", is_default: false }],
      payment_types: PAYMENTS.slice(0, 3),
    }));
    renderPage();
    expect(await screen.findByRole("heading", { name: /^Everything is set up/ }))
      .toBeInTheDocument();
    expect(screen.queryByText("What is left to do")).not.toBeInTheDocument();
  });

  it("never says all is set up when it cannot know the register's numbers", async () => {
    // A person without Add on departments cannot ask which numbers are
    // missing; the last close still says one is.
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["chart_of_accounts.update"] });
    fetchAccounts.mockResolvedValue(page({
      departments: [GROCERY], payment_types: PAYMENTS.slice(0, 3),
      last_close: {
        date: "2026-11-27", ready: false, problem: "departments",
        values: {}, counts: {},
      },
    }));
    renderPage();
    expect(await screen.findByRole("heading", { name: "What is left to do" }))
      .toBeInTheDocument();
    expect(screen.queryByText(/^Everything is set up/)).not.toBeInTheDocument();
    expect(screen.queryByText("Every register department is set up.")).not.toBeInTheDocument();
  });

  it("points at Departments when none has a register number", async () => {
    fetchAccounts.mockResolvedValue(page({ departments: [] }));
    renderPage();
    expect(await screen.findByText("No departments yet"))
      .toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open departments" }))
      .toHaveAttribute("href", "/account/departments");
    expect(screen.queryByRole("button", { name: "Save changes" }))
      .not.toBeInTheDocument();
  });

  it("tells a store without the register feed so, not an error", async () => {
    fetchAccounts.mockRejectedValue(new ApiError(404, "Not on", {}));
    renderPage();
    expect(await screen.findByText("Not switched on for this store"))
      .toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("offers Retry when the page cannot load", async () => {
    fetchAccounts.mockRejectedValue(new ApiError(500, "boom", {}));
    renderPage();
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("sends a department's discounts and refunds to lines of their own", async () => {
    const DRINKS = dept({
      department_id: 6, name: "Drinks", pos_codes: ["30"],
      department_type: "merchandise", line: "lottery_sales", is_default: false,
      // Net 930.00: gross 1,000.00, discounts -50.00, refunds -20.00.
      last_amount_cents: 93_000,
      last_discount_cents: -5_000, last_refund_cents: -2_000,
    });
    fetchAccounts.mockResolvedValue(page({ departments: [GROCERY, DRINKS] }));
    saveStoreBookAccounts.mockResolvedValue(page({ departments: [GROCERY, DRINKS] }));
    renderPage();
    const drinks = await row("Drinks");
    const discounts = drinks.getByLabelText("Drinks: discounts go to");
    const refunds = drinks.getByLabelText("Drinks: refunds go to");
    // Left in the sales until the store says otherwise.
    expect(discounts).toHaveValue("");
    expect(refunds).toHaveValue("");
    expect(within(discounts).getAllByRole("option")[0])
      .toHaveTextContent("Leave in sales");
    expect(drinks.getByText("Discounts go to")).toBeInTheDocument();
    expect(drinks.getByText("Refunds go to")).toBeInTheDocument();
    expect(drinks.getByText("Latest close: -$50.00")).toBeInTheDocument();
    expect(drinks.getByText("Latest close: -$20.00")).toBeInTheDocument();
    // Neither apart: the sales line holds the net sale.
    expect(drinks.getByText("+$930.00")).toBeInTheDocument();

    await userEvent.selectOptions(discounts, "paid_out_expenses");
    // Discounts apart: gross less refunds.
    expect(drinks.getByText("+$980.00")).toBeInTheDocument();
    await userEvent.selectOptions(refunds, "cards");
    // Both apart: the gross.
    expect(drinks.getByText("+$1,000.00")).toBeInTheDocument();
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ departments: [{
      department_id: 6, line: "lottery_sales", effect: 1,
      discount_line: "paid_out_expenses", refund_line: "cards",
    }] });
  });

  it("puts them back in the sales, and hides them for a department on no line", async () => {
    fetchAccounts.mockResolvedValue(page({
      departments: [{
        ...GROCERY, discount_line: "paid_out_expenses", is_default: false,
      }, PHONE],
    }));
    saveStoreBookAccounts.mockResolvedValue(page());
    renderPage();
    const grocery = await row("Grocery");
    const discounts = grocery.getByLabelText("Grocery: discounts go to");
    expect(discounts).toHaveValue("paid_out_expenses");
    expect(grocery.getByText("Changed")).toBeInTheDocument();
    await userEvent.selectOptions(discounts, "");
    expect(grocery.queryByText("Changed")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ departments: [{
      department_id: 1, line: "merchandise", effect: 1,
      discount_line: null, refund_line: null,
    }] });

    const phone = await row("Phone cards");
    expect(phone.queryByLabelText("Phone cards: discounts go to")).not.toBeInTheDocument();
    expect(phone.queryByLabelText("Phone cards: refunds go to")).not.toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    expect(within(paidOut.getByLabelText(
      "Dónde aparece Lottery Paid Out en el libro diario",
    )).getAllByRole("option").map((o) => o.textContent))
      .toEqual(["Entra", "Sale", "No mostrar"]);
    expect(screen.getByRole("heading", { name: /Catálogo de cuentas/ }))
      .toBeInTheDocument();
    expect(paidOut.getByLabelText("Lottery Paid Out: los descuentos van a"))
      .toHaveValue("");
    expect(paidOut.getAllByRole("option", { name: "Dejar en ventas" }))
      .toHaveLength(2);
    expect(englishLeftovers(document.body, ["coa."]))
      .toEqual([]);
  });
});

// ── The store's own lines ──────────────────────────────────────

// A layout with one line the store added in Sales ("Club Citgo") and
// one in Tenders ("EBT"), as the server sends it.
const OWN_LAYOUT = LAYOUT.map((column) => ({
  ...column,
  sections: [
    ...column.sections,
    ...(column.column === "sales"
      ? [{ key: "store_lines", label: "Your lines", fields: [{ key: "line:7", label: "Club Citgo" }] }]
      : [{ key: "store_lines", label: "Your lines", fields: [{ key: "line:8", label: "EBT" }] }]),
  ],
}));
const OWN = page({
  layout: OWN_LAYOUT,
  lines: linesOf(OWN_LAYOUT, {
    "line:7": { in_use: false },
    "line:8": { in_use: true },
    "cards": { hidden: true },
  }),
  targets: [...page().targets, "line:7", "line:8"],
});

describe("Chart of accounts: the store's own lines", () => {
  it("names the store's own line a department is on, and says when it is off", async () => {
    fetchAccounts.mockResolvedValue({
      ...OWN,
      departments: [
        { ...LOTTO, line: "line:7", is_default: false },
        { ...GROCERY, line: "cards", is_default: false },
      ],
    });
    renderPage();
    expect((await row("Lotto Paid In")).getByText("Club Citgo", { selector: "span" }))
      .toBeInTheDocument();
    const grocery = await row("Grocery");
    expect(grocery.getByLabelText("Where Grocery shows on the Daily book")).toHaveValue("out");
    expect(grocery.getByText("Cards (off)")).toBeInTheDocument();
  });

  it("opens the Lines tab from the address and lists every line by column", async () => {
    fetchAccounts.mockResolvedValue(OWN);
    renderPage("/account/chart-of-accounts?tab=lines");
    expect(await screen.findByRole("tab", { name: "Lines", selected: true })).toBeInTheDocument();
    expect(screen.getByText("Club Citgo")).toBeInTheDocument();
    expect(screen.getAllByText("Yours")).toHaveLength(2);
    // Cards is off: folded under its column, its switch off.
    expect(screen.getByRole("switch", { name: "Cards on the daily book" }))
      .not.toBeChecked();
    const fold = screen.getByText("Switched off (1)").closest("details") as HTMLElement;
    expect(fold).not.toHaveAttribute("open");
    expect(within(fold).getByText("Cards")).toBeInTheDocument();
    expect(within(fold).queryByText("EBT")).not.toBeInTheDocument();
  });

  it("marks the lines a store cannot switch off, the ones out of the total and a type's line", async () => {
    fetchAccounts.mockResolvedValue({
      ...OWN,
      lines: linesOf(OWN_LAYOUT, {
        "line:7": { in_use: true, type_key: "lottery_cash" },
        "taxable_sales": { always_on: true },
        "sales_tax": { in_total: false },
      }),
    });
    renderPage("/account/chart-of-accounts?tab=lines");
    expect(await screen.findByText("For Lottery Paid Out")).toBeInTheDocument();
    // A type's line is not tagged as typed by hand.
    expect(screen.getAllByText("Yours")).toHaveLength(1);
    expect(screen.getByText("Always on")).toBeInTheDocument();
    expect(screen.queryByRole("switch", { name: "Taxable on the daily book" }))
      .not.toBeInTheDocument();
    expect(screen.getByText("Not in the total")).toBeInTheDocument();
    // Deposit & balance and Hidden have no line: they are still
    // shown, and say so. Hidden is seldom used: folded.
    expect(screen.getAllByText("No lines in this column yet.")).toHaveLength(2);
    expect(screen.getByText(/^Hidden \(P&L only\)/).closest("details"))
      .not.toHaveAttribute("open");
    // A line's code is a formula's word, never on the list (owner,
    // 2026-12-22: "LOTTERY_SALES q araha ha?").
    expect(screen.queryByText("TAXABLE_SALES")).not.toBeInTheDocument();
  });

  it("says when a type's line has no department, and when to use Safe drop", async () => {
    const layout = [...LAYOUT, {
      column: "tenders", label: "Out",
      sections: [{ key: "safe", label: "Safe", fields: [{ key: "safe_drop", label: "Safe drop" }] }],
    }] as typeof LAYOUT;
    fetchAccounts.mockResolvedValue({
      ...OWN, layout,
      lines: linesOf([...OWN_LAYOUT, ...layout.slice(-1)], {
        "line:7": { in_use: false, type_key: "lottery_sell" },
        "line:8": { in_use: true, type_key: "lottery_cash" },
      }),
    });
    renderPage("/account/chart-of-accounts?tab=lines");
    expect(await screen.findAllByText("No department uses it yet")).toHaveLength(1);
    expect(screen.getByText(/only if you count the drawer alone/)).toBeInTheDocument();
  });

  it("adds the ready-made lines the person ticked, never one it has", async () => {
    const base = { category: "revenue", type_key: null, note: "" };
    starters = [
      { ...base, id: 1, level: "basic", name: "Lottery sales", column: "sales", note: "Scratch tickets sold.", have: true },
      { ...base, id: 2, level: "basic", name: "Bank deposit", column: "deposit", note: "Cash taken to the bank.", have: false },
      { ...base, id: 3, level: "advanced", name: "Gift cards sold", column: "sales", have: false },
    ];
    fetchAccounts.mockResolvedValue(OWN);
    takeStarterLines.mockResolvedValue(OWN);
    renderPage("/account/chart-of-accounts?tab=lines");
    await userEvent.click(await screen.findByRole("button", { name: "Add ready-made lines" }));
    const dialog = within(await screen.findByRole("dialog"));
    // A level with no line is left out.
    expect(dialog.getByRole("heading", { name: "Basic" })).toBeInTheDocument();
    expect(dialog.getByRole("heading", { name: "Advanced" })).toBeInTheDocument();
    expect(dialog.queryByRole("heading", { name: "More services" })).not.toBeInTheDocument();
    const have = dialog.getByRole("checkbox", { name: /Lottery sales/ });
    expect(have).toBeChecked();
    expect(have).toBeDisabled();
    expect(dialog.getByText("Already added")).toBeInTheDocument();
    // Nothing is ticked beforehand: a person asks for every line.
    expect(dialog.getByRole("checkbox", { name: /Bank deposit/ })).not.toBeChecked();
    expect(dialog.getByRole("button", { name: "Add lines" })).toBeDisabled();
    await userEvent.click(dialog.getByRole("checkbox", { name: /Bank deposit/ }));
    await userEvent.click(dialog.getByRole("button", { name: "Add 1 line" }));
    await waitFor(() => expect(takeStarterLines).toHaveBeenCalledWith([2]));
    expect(await screen.findByText("1 line added to the daily book.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("keeps the ticks and says why when the lines could not be added", async () => {
    starters = [{
      id: 2, level: "basic", name: "Bank deposit", column: "deposit",
      category: "asset", type_key: null, note: "", have: false,
    }];
    takeStarterLines.mockRejectedValue(new ApiError(422, "Pick lines from the list.", {}));
    renderPage("/account/chart-of-accounts?tab=lines");
    await userEvent.click(await screen.findByRole("button", { name: "Add ready-made lines" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("checkbox", { name: /Bank deposit/ }));
    await userEvent.click(dialog.getByRole("button", { name: "Add 1 line" }));
    expect(await dialog.findByText("Pick lines from the list.")).toBeInTheDocument();
    expect(dialog.getByRole("checkbox", { name: /Bank deposit/ })).toBeChecked();
  });

  async function openAdd() {
    renderPage("/account/chart-of-accounts?tab=lines");
    await screen.findByRole("tab", { name: "Lines", selected: true });
    await userEvent.click(screen.getByRole("button", { name: "Add line" }));
    return within(await screen.findByRole("dialog"));
  }

  it("adds a line with its name, column and account", async () => {
    addStoreBookLine.mockResolvedValue(OWN);
    const dialog = await openAdd();
    const add = dialog.getByRole("button", { name: "Add line" });
    expect(add).toBeDisabled();
    await userEvent.type(dialog.getByLabelText(/^Name/), "  Club Citgo ");
    // The code the server will make, shown before it is typed.
    expect(dialog.getByLabelText(/^Code/)).toHaveAttribute("placeholder", "CLUB_CITGO");
    await userEvent.selectOptions(dialog.getByLabelText("Column"), "tenders");
    // The category follows the column until somebody picks one.
    expect(dialog.getByLabelText(/^Category/)).toHaveValue("tender");
    await userEvent.click(add);
    await waitFor(() => expect(addStoreBookLine).toHaveBeenCalledWith({
      name: "Club Citgo", column: "tenders", code: undefined, category: "tender",
      in_total: true, source: "entry", formula: undefined, carry_from: undefined,
    }));
    expect(await screen.findByText("Club Citgo added to the daily book.")).toBeInTheDocument();
  });

  it("builds a formula from the lines, signs and settings", async () => {
    addStoreBookLine.mockResolvedValue(OWN);
    const dialog = await openAdd();
    await userEvent.type(dialog.getByLabelText(/^Name/), "Total merchandise");
    await userEvent.selectOptions(
      dialog.getByLabelText("Where its figure comes from"), "formula",
    );
    await userEvent.click(dialog.getByRole("checkbox", { name: /Count in the column total/ }));
    await userEvent.selectOptions(dialog.getByLabelText("Put in a line"), "TAXABLE_SALES");
    await userEvent.click(dialog.getByRole("button", { name: "Put + in the formula" }));
    await userEvent.selectOptions(dialog.getByLabelText("Put in a line"), "NON_TAXABLE_SALES");
    expect(dialog.getByLabelText(/^Formula/)).toHaveValue("TAXABLE_SALES + NON_TAXABLE_SALES");
    await userEvent.click(dialog.getByRole("button", { name: "Add line" }));
    await waitFor(() => expect(addStoreBookLine).toHaveBeenCalledWith(expect.objectContaining({
      name: "Total merchandise", source: "formula", in_total: false,
      formula: "TAXABLE_SALES + NON_TAXABLE_SALES",
    })));
  });

  it("says why a line could not be added", async () => {
    addStoreBookLine.mockRejectedValue(
      new ApiError(422, "Total: no line has the code NOPE.", {}),
    );
    const dialog = await openAdd();
    await userEvent.type(dialog.getByLabelText(/^Name/), "Total");
    await userEvent.click(dialog.getByRole("button", { name: "Add line" }));
    expect(await dialog.findByText("Total: no line has the code NOPE.")).toBeInTheDocument();
  });

  it("hides and shows a line at once", async () => {
    fetchAccounts.mockResolvedValue(OWN);
    updateStoreBookLine.mockResolvedValue(OWN);
    renderPage("/account/chart-of-accounts?tab=lines");
    await userEvent.click(await screen.findByRole("switch", {
      name: "Lottery sales on the daily book",
    }));
    await waitFor(() =>
      expect(updateStoreBookLine).toHaveBeenCalledWith("lottery_sales", { hidden: true }));
    expect(await screen.findByText("Lottery sales is off the daily book."))
      .toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: "Cards on the daily book" }));
    await waitFor(() =>
      expect(updateStoreBookLine).toHaveBeenCalledWith("cards", { hidden: false }));
  });

  it("asks before a line the register fills is switched off", async () => {
    fetchAccounts.mockResolvedValue({ ...OWN, departments: OWN.departments.map((d, i) => (
      i === 0 ? { ...d, is_active: true, line: "lottery_sales" } : d)) });
    updateStoreBookLine.mockResolvedValue(OWN);
    renderPage("/account/chart-of-accounts?tab=lines");
    const line = { name: "Lottery sales on the daily book" };
    await userEvent.click(await screen.findByRole("switch", line));
    let dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(OWN.departments[0].name);
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(updateStoreBookLine).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("switch", line));
    dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Switch off" }));
    await waitFor(() =>
      expect(updateStoreBookLine).toHaveBeenCalledWith("lottery_sales", { hidden: true }));
  });

  // UI-STANDARDS §7: the row opens its form; no Edit item beside it.
  it("opens the store's own line from its row; a built-in one does not open", async () => {
    fetchAccounts.mockResolvedValue(OWN);
    updateStoreBookLine.mockResolvedValue(OWN);
    renderPage("/account/chart-of-accounts?tab=lines");
    await screen.findByText("Club Citgo");
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    // Each column is a kit table with a blank header over the row's
    // other jobs.
    expect(screen.getAllByRole("columnheader", { name: "Line" }).length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole("button", { name: "Open Club Citgo" }));
    const dialog = await screen.findByRole("dialog");
    const box = within(dialog).getByLabelText(/^Name/);
    expect(box).toHaveValue("Club Citgo");
    await userEvent.clear(box);
    await userEvent.type(box, "Club Citgo points");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(updateStoreBookLine).toHaveBeenCalledWith("line:7", expect.objectContaining({
        name: "Club Citgo points", code: undefined, source: "entry",
      })));
    expect(await screen.findByText("Club Citgo points saved.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open Lottery sales" })).not.toBeInTheDocument();
    // Clicking a built-in row opens nothing; its switch still works alone.
    await userEvent.click(screen.getByText("Lottery sales"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("marks a worked-out line and keeps a line a formula uses", async () => {
    fetchAccounts.mockResolvedValue({
      ...OWN,
      lines: linesOf(OWN_LAYOUT, {
        "line:7": {
          in_use: false, source: "formula", formula: "CARDS * 2",
          used_by: "Commission",
        },
      }),
    });
    renderPage("/account/chart-of-accounts?tab=lines");
    const club = within(
      (await screen.findByText("Club Citgo")).closest("tr") as HTMLElement,
    );
    expect(club.getByText("Formula")).toBeInTheDocument();
    // Unused, but a formula names it: no Delete.
    expect(club.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("deletes only an unused line of the store's own, after asking", async () => {
    fetchAccounts.mockResolvedValue(OWN);
    deleteStoreBookLine.mockResolvedValue(page());
    renderPage("/account/chart-of-accounts?tab=lines");
    // EBT holds something: no Delete, only hiding.
    const ebt = within((await screen.findAllByText("EBT"))[0].closest("tr") as HTMLElement);
    expect(ebt.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    // The Delete is not just gone: the page says what to do instead,
    // once, not on every row, behind the (i) of the list.
    expect(tipText(screen.getByRole("heading", { name: /^Your daily book's lines/ }))).toMatch(/cannot be deleted, only switched off/);
    const club = within(screen.getByText("Club Citgo").closest("tr") as HTMLElement);
    await userEvent.click(club.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Delete Club Citgo\?/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteStoreBookLine).toHaveBeenCalledWith("line:7"));
    expect(await screen.findByText("Line deleted.")).toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    fetchAccounts.mockResolvedValue(OWN);
    renderPage("/account/chart-of-accounts?tab=lines");
    expect(await screen.findByRole("tab", { name: "Líneas", selected: true })).toBeInTheDocument();
    expect(screen.getAllByText("Tuya")).toHaveLength(2);
    expect(englishLeftovers(document.body, ["coa."])).toEqual([]);
    starters = [{
      id: 2, level: "basic", name: "Depósito", column: "deposit",
      category: "asset", type_key: null, note: "", have: false,
    }];
    await userEvent.click(screen.getByRole("button", { name: "Agregar líneas ya hechas" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Básico" })).toBeInTheDocument();
    expect(englishLeftovers(dialog, ["readyLines.", "coa."])).toEqual([]);
  });
  it("payment types: says where each number goes and saves the changes", async () => {
    saveStoreBookAccounts.mockResolvedValue(page());
    renderPage("/account/chart-of-accounts?tab=payments");
    expect(await screen.findByRole("tab", { name: "Payment types", selected: true })).toBeInTheDocument();
    // A number never placed says so; a placed one does not.
    const three = within(screen.getByText("3").closest("tr") as HTMLElement);
    expect(three.queryByText("Not placed")).not.toBeInTheDocument();
    const eight = within(screen.getByText("8").closest("tr") as HTMLElement);
    expect(eight.getByText("Not placed")).toBeInTheDocument();
    expect(eight.getByText("$7.32")).toBeInTheDocument();
    expect(screen.getByLabelText("Name for payment type 4")).toHaveValue("Debit");

    await userEvent.selectOptions(screen.getByLabelText("Where payment type 8 goes"), "card");
    await userEvent.type(screen.getByLabelText("Name for payment type 8"), "EBT");
    await userEvent.selectOptions(screen.getByLabelText("Where payment type 3 goes"), "none");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ payment_types: [
      { code: "3", place: "none", name: "" },
      { code: "8", place: "card", name: "EBT" },
    ] });
    expect(await screen.findByText("Payment types saved.")).toBeInTheDocument();
  });

  // A tab switch used to drop what was typed (2026-12-17).
  it("payment types: keeps what was changed across a tab switch", async () => {
    renderPage("/account/chart-of-accounts?tab=payments");
    await userEvent.selectOptions(
      await screen.findByLabelText("Where payment type 8 goes"), "card",
    );
    await userEvent.type(screen.getByLabelText("Name for payment type 8"), "EBT");
    await userEvent.click(screen.getByRole("tab", { name: "Lines" }));
    await screen.findByRole("tab", { name: "Lines", selected: true });
    await userEvent.click(screen.getByRole("tab", { name: "Payment types" }));
    expect(await screen.findByLabelText("Where payment type 8 goes")).toHaveValue("card");
    expect(screen.getByLabelText("Name for payment type 8")).toHaveValue("EBT");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
  });

  it("payment types: a name alone cannot save a number with no place", async () => {
    renderPage("/account/chart-of-accounts?tab=payments");
    await userEvent.type(await screen.findByLabelText("Name for payment type 8"), "EBT");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Choose where payment type 8 goes.")).toBeInTheDocument();
    expect(saveStoreBookAccounts).not.toHaveBeenCalled();
  });

  it("payment types: empty until the register sends a day close", async () => {
    fetchAccounts.mockResolvedValue(page({ payment_types: [] }));
    renderPage("/account/chart-of-accounts?tab=payments");
    expect(await screen.findByText("No payment types yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  });

  it("payment types read in Spanish", async () => {
    setLanguage("es");
    renderPage("/account/chart-of-accounts?tab=payments");
    expect(await screen.findByRole("tab", { name: "Formas de pago", selected: true })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["pay.", "coa."])).toEqual([]);
  });
});

