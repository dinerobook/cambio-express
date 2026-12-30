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
import { signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";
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
const deleteStoreBookPaymentType = vi.fn();
const fetchLines = vi.fn();
let missingNumbers: unknown[] = [];
// The store's switches; undefined = not answered yet.
let features: string[] | undefined;

vi.mock("../api/account", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/account")>()),
  useSessionStatus: () => ({ data: features && { features } }),
}));

vi.mock("../api/dayclose", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/dayclose")>()),
  useDepartmentTypes: () => seedTypesQuery(),
  useMissingDepartmentNumbers: () => ({ data: { numbers: missingNumbers } }),
}));

// The real hook's cache key, fed by `fetchAccounts`, so what the page
// stores after a save is what it then renders.
vi.mock("../api/storebook", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/storebook")>()),
  useStoreBookAccounts: (enabled = true) => useQuery({
    enabled,
    queryKey: ["storebook", "accounts", 1],
    queryFn: () => fetchAccounts(),
    retry: false,
  }),
  useStoreBookLines: () => useQuery({
    queryKey: ["storebook", "lines", 1],
    queryFn: () => fetchLines(),
    retry: false,
  }),
  saveStoreBookAccounts: (...a: unknown[]) => saveStoreBookAccounts(...a),
  deleteStoreBookPaymentType: (...a: unknown[]) => deleteStoreBookPaymentType(...a),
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
        { key: "fuel_amount", label: "Fuel sales" },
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
        { key: "paid_out_purchases", label: "Cash purchases" },
      ] },
    ],
  },
];

function dept(over: Record<string, unknown>) {
  return {
    department_id: 0, name: "", pos_codes: [], department_type: "merchandise",
    is_active: true, line: "merchandise", effect: 1,
    default_line: "merchandise", default_effect: 1,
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

/** Every field of a layout as a line, as the server sends. */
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

// One the store added itself: the register never sent it.
const ADDED = {
  code: "9", name: "Gift card", place: "own", line: "line:9",
  last_date: null, last_amount_cents: null,
};

// What every store starts with (owner, 2026-12-28), before the register
// sent anything.
const READY_MADE = [
  ["1", "Cash", "cash", null], ["3", "Credit card", "card", "cards"],
  ["4", "Debit card", "card", "cards"], ["8", "EBT Food", "ebt", "ebt"],
  ["202", "Pump credit", "pump", "gas_pos_cards"],
  ["203", "Pump debit", "pump", "gas_pos_cards"],
].map(([code, name, place, line]) => ({
  code, name, place, line, last_date: null, last_amount_cents: null,
}));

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
      { line: "gas_pos_cards", source: "payment_types", detail: "" },
    ],
    last_close: {
      date: "2026-09-14", ready: true, problem: "",
      values: { sales_tax: 4_100, cards: 55_000 },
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
  deleteStoreBookPaymentType.mockReset();
  fetchLines.mockReset().mockResolvedValue({ ready: [], lines: linesOf(LAYOUT) });
  missingNumbers = [];
  features = ["module_day_close", "register_day_book"];
});
afterEach(() => setLanguage("en"));

describe("Chart of accounts", () => {
  it("shows where each department goes and what that puts on the line", async () => {
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    expect(paidOut.getByText("POS no 6 · Lottery")).toBeInTheDocument();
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
    expect(phone.getByText("POS no 50, 51 · Service")).toBeInTheDocument();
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
      departments: [{ ...GROCERY, name: "Beer", line: "line:9" }],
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
      departments: [{ ...FUEL, line: "none" }],
    }));
    renderPage();
    const fuel = await row("Fuel 1");
    await userEvent.selectOptions(
      fuel.getByLabelText("Where Fuel 1 shows on the Daily book"), "in",
    );
    expect(fuel.getByText("Fuel sales", { selector: "span" })).toBeInTheDocument();
  });

  it("marks a changed row and saves only that row", async () => {
    saveStoreBookAccounts.mockResolvedValue(page({
      departments: [
        GROCERY, { ...PAID_OUT, line: "line:9", effect: 1 },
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
    await userEvent.type(screen.getByLabelText("Search"), "lott");
    expect(screen.queryByText("Grocery")).not.toBeInTheDocument();
    expect(screen.getByText("Lottery Paid Out")).toBeInTheDocument();
    expect(screen.getByText("Lotto Paid In")).toBeInTheDocument();
    // A register number finds its department too.
    await userEvent.clear(screen.getByLabelText("Search"));
    await userEvent.type(screen.getByLabelText("Search"), "1024");
    expect(screen.getByText("Fuel 1")).toBeInTheDocument();
    expect(screen.queryByText("Lottery Paid Out")).not.toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("Search"));

    await userEvent.selectOptions(screen.getByLabelText("Show"), "waiting");
    expect(screen.getByText("Phone cards")).toBeInTheDocument();
    expect(screen.queryByText("Grocery")).not.toBeInTheDocument();

    // It waits for an answer: not one somebody said not to show.
    await userEvent.selectOptions(screen.getByLabelText("Show"), "none");
    expect(screen.queryByText("Phone cards")).not.toBeInTheDocument();
    // Goods have no line of their own.
    expect(screen.getByText("Grocery")).toBeInTheDocument();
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
    // No number is marked "Paid at the pump": it says so.
    expect(fixed.getByText("No payment type set up for it yet")).toBeInTheDocument();
  });

  it("says when the latest close cannot be worked out with these choices", async () => {
    fetchAccounts.mockResolvedValue(page({
      last_close: {
        date: "2026-09-14", ready: false, problem: "tax_split",
        values: {},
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
    expect(steps.getByText(/^1 way of paying is not set up yet/)).toBeInTheDocument();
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

  it("says so when nothing is left; a No line somebody chose is an answer", async () => {
    fetchAccounts.mockResolvedValue(page({
      departments: [GROCERY, { ...LOTTO, line: "none" }],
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
        values: {},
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
    signInAs({ permissions: ["chart_of_accounts.update"] });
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
      department_type: "merchandise", line: "lottery_sales",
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
        ...GROCERY, discount_line: "paid_out_expenses",
      }, PHONE],
    }));
    saveStoreBookAccounts.mockResolvedValue(page());
    renderPage();
    const grocery = await row("Grocery");
    const discounts = grocery.getByLabelText("Grocery: discounts go to");
    expect(discounts).toHaveValue("paid_out_expenses");
    await userEvent.selectOptions(discounts, "");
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

describe("Chart of accounts: lines and payment types", () => {
  it("has two tabs; an old link to the Lines tab opens Departments", async () => {
    signInAs({ permissions: ["chart_of_accounts.update"] });
    renderPage("/account/chart-of-accounts?tab=lines");
    expect(await screen.findByRole("tab", { name: "Departments", selected: true }))
      .toBeInTheDocument();
    expect(screen.getAllByRole("tab")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /Reset/ })).toBeNull();
  });

  it("names the store's own line a department is on, and says when it is off", async () => {
    fetchAccounts.mockResolvedValue({
      ...OWN,
      departments: [
        { ...LOTTO, line: "line:7" },
        { ...GROCERY, line: "cards" },
      ],
    });
    renderPage();
    expect((await row("Lotto Paid In")).getByText("Club Citgo", { selector: "span" }))
      .toBeInTheDocument();
    const grocery = await row("Grocery");
    expect(grocery.getByLabelText("Where Grocery shows on the Daily book")).toHaveValue("out");
    expect(grocery.getByText("Cards (off)")).toBeInTheDocument();
  });

  it("payment types: says where each number goes and saves the changes", async () => {
    saveStoreBookAccounts.mockResolvedValue(page());
    renderPage("/account/chart-of-accounts?tab=payments");
    expect(await screen.findByRole("tab", { name: "Payment types", selected: true })).toBeInTheDocument();
    // A number never placed says so; a placed one does not.
    const three = within((await screen.findByText("3")).closest("tr") as HTMLElement);
    expect(three.queryByText("Not set up")).not.toBeInTheDocument();
    const eight = within(screen.getByText("8").closest("tr") as HTMLElement);
    expect(eight.getByText("Not set up")).toBeInTheDocument();
    expect(eight.getByText("$7.32")).toBeInTheDocument();
    expect(screen.getByLabelText("Name for payment type 4")).toHaveValue("Debit");

    await userEvent.selectOptions(screen.getByLabelText("Kind of payment for number 8"), "card");
    await userEvent.type(screen.getByLabelText("Name for payment type 8"), "EBT");
    await userEvent.selectOptions(screen.getByLabelText("Kind of payment for number 3"), "none");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ payment_types: [
      { code: "3", place: "none", name: "", add: false },
      { code: "8", place: "card", name: "EBT", add: false },
    ] });
    expect(await screen.findByText("Payment types saved.")).toBeInTheDocument();
  });

  // A tab switch used to drop what was typed (2026-12-17).
  it("payment types: keeps what was changed across a tab switch", async () => {
    renderPage("/account/chart-of-accounts?tab=payments");
    await userEvent.selectOptions(
      await screen.findByLabelText("Kind of payment for number 8"), "card",
    );
    await userEvent.type(screen.getByLabelText("Name for payment type 8"), "EBT");
    await userEvent.click(screen.getByRole("tab", { name: "Departments" }));
    await screen.findByRole("tab", { name: "Departments", selected: true });
    await userEvent.click(screen.getByRole("tab", { name: "Payment types" }));
    expect(await screen.findByLabelText("Kind of payment for number 8")).toHaveValue("card");
    expect(screen.getByLabelText("Name for payment type 8")).toHaveValue("EBT");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
  });

  it("payment types: a name alone cannot save a number with no place", async () => {
    renderPage("/account/chart-of-accounts?tab=payments");
    await userEvent.type(await screen.findByLabelText("Name for payment type 8"), "EBT");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Choose what kind of payment number 8 is.")).toBeInTheDocument();
    expect(saveStoreBookAccounts).not.toHaveBeenCalled();
  });

  // Owner, 2026-12-28: "haar store k liya uper wala hi kardo but agar
  // usko edit karna ho toh kar sake".
  it("payment types: a new store has the six usual numbers and changes one", async () => {
    fetchAccounts.mockResolvedValue(page({ payment_types: READY_MADE }));
    saveStoreBookAccounts.mockResolvedValue(page({ payment_types: READY_MADE }));
    renderPage("/account/chart-of-accounts?tab=payments");
    expect(await screen.findByLabelText("Name for payment type 3")).toHaveValue("Credit card");
    expect(screen.getByLabelText("Kind of payment for number 3")).toHaveValue("card");
    expect(screen.getByLabelText("Kind of payment for number 8")).toHaveValue("ebt");
    expect(screen.getByLabelText("Kind of payment for number 203")).toHaveValue("pump");
    expect(screen.queryByText("Not set up")).not.toBeInTheDocument();
    // No Delete without its box, not even on one never sent.
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();

    await userEvent.clear(screen.getByLabelText("Name for payment type 3"));
    await userEvent.type(screen.getByLabelText("Name for payment type 3"), "Check");
    await userEvent.selectOptions(screen.getByLabelText("Kind of payment for number 3"), "cash");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledWith({
      payment_types: [{ code: "3", place: "cash", name: "Check", add: false }],
    }));
  });

  it("payment types: the six usual numbers can be deleted with the Delete box", async () => {
    signInAs({ also: ["chart_of_accounts.delete"] });
    fetchAccounts.mockResolvedValue(page({ payment_types: READY_MADE }));
    deleteStoreBookPaymentType.mockResolvedValue(
      page({ payment_types: READY_MADE.slice(0, 5) }),
    );
    renderPage("/account/chart-of-accounts?tab=payments");
    const buttons = await screen.findAllByRole("button", { name: "Delete" });
    expect(buttons).toHaveLength(6);
    await userEvent.click(buttons[5]);
    const ask = within(await screen.findByRole("dialog", { name: "Delete payment type 203?" }));
    expect(ask.getByText(/You can add it again/)).toBeInTheDocument();
    await userEvent.click(ask.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteStoreBookPaymentType).toHaveBeenCalledWith("203"));
    await waitFor(() => expect(
      screen.queryByLabelText("Name for payment type 203")).not.toBeInTheDocument());
  });

  // Its payment types are ready from the start, its departments are not:
  // the page said "Everything is set up" above "No departments yet".
  it("the steps send a new store to its departments, its payments ticked", async () => {
    fetchAccounts.mockResolvedValue(page({
      departments: [], payment_types: READY_MADE, last_close: null,
    }));
    renderPage();
    expect(await screen.findByText("Every way of paying is set up.")).toBeInTheDocument();
    expect(screen.getByText("Add your store's departments.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set up departments" }))
      .toHaveAttribute("href", "/account/departments");
    expect(screen.queryByText("Every department has its place.")).not.toBeInTheDocument();
    expect(screen.queryByText(/^Everything is set up/)).not.toBeInTheDocument();
  });

  it("the steps give no button to a person who cannot add a department", async () => {
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["chart_of_accounts.update"] });
    fetchAccounts.mockResolvedValue(page({
      departments: [], payment_types: READY_MADE, last_close: null,
    }));
    renderPage();
    expect(await screen.findByText("Add your store's departments.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Set up departments" })).not.toBeInTheDocument();
  });

  // Owner, 2026-12-24: adding needs no day close. Reached now by a store
  // that deleted all six.
  it("payment types: an empty list is filled by hand", async () => {
    fetchAccounts.mockResolvedValue(page({ payment_types: [] }));
    saveStoreBookAccounts.mockResolvedValue(page({ payment_types: [ADDED] }));
    renderPage("/account/chart-of-accounts?tab=payments");
    expect(await screen.findByText("No payment types yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();

    await userEvent.click(screen.getAllByRole("button", { name: "+ Add payment type" })[1]);
    const popup = within(await screen.findByRole("dialog", { name: "Add payment type" }));
    expect(popup.getByText(/Tender Code Report/)).toBeInTheDocument();
    const add = popup.getByRole("button", { name: "Add payment type" });
    expect(add).toBeDisabled();
    await userEvent.type(popup.getByLabelText(/^Number/), "0 09");
    await userEvent.type(popup.getByLabelText(/^Name/), "Gift card");
    await userEvent.selectOptions(popup.getByLabelText(/^What kind of payment is it/), "own");
    expect(popup.getByText(/It gets a line of its own in Out/)).toBeInTheDocument();

    // One after another, without closing it.
    await userEvent.click(popup.getByRole("button", { name: "Save and add another" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledWith({
      payment_types: [{ code: "9", name: "Gift card", place: "own", add: true }],
    }));
    await waitFor(() => expect(popup.getByLabelText(/^Number/)).toHaveValue(""));
    expect(popup.getByLabelText(/^Number/)).toHaveFocus();
    // It is in the list now, so its number is refused.
    await userEvent.type(popup.getByLabelText(/^Number/), "9");
    expect(popup.getByText(/Number 9 is in the list already/)).toBeInTheDocument();
    await userEvent.click(popup.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByText("Line: Gift card")).toBeInTheDocument();
  });

  it("payment types: a refused one keeps what was typed", async () => {
    saveStoreBookAccounts.mockRejectedValue(new Error("boom"));
    renderPage("/account/chart-of-accounts?tab=payments");
    await userEvent.click(await screen.findByRole("button", { name: "+ Add payment type" }));
    const popup = within(await screen.findByRole("dialog"));
    await userEvent.type(popup.getByLabelText(/^Number/), "9");
    await userEvent.type(popup.getByLabelText(/^Name/), "Coupon");
    await userEvent.selectOptions(popup.getByLabelText(/^What kind of payment is it/), "none");
    expect(popup.getByText(/will look short/)).toBeInTheDocument();
    await userEvent.click(popup.getByRole("button", { name: "Add payment type" }));
    expect(await popup.findByRole("alert")).toBeInTheDocument();
    expect(popup.getByLabelText(/^Name/)).toHaveValue("Coupon");
  });

  it("payment types: deletes only a number the register never sent", async () => {
    signInAs({ also: ["chart_of_accounts.delete"] });
    fetchAccounts.mockResolvedValue(page({ payment_types: [...PAYMENTS, ADDED] }));
    deleteStoreBookPaymentType.mockResolvedValue(page());
    renderPage("/account/chart-of-accounts?tab=payments");
    const buttons = await screen.findAllByRole("button", { name: "Delete" });
    expect(buttons).toHaveLength(1);
    await userEvent.click(buttons[0]);
    const ask = within(await screen.findByRole("dialog", { name: "Delete payment type 9?" }));
    await userEvent.click(ask.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteStoreBookPaymentType).toHaveBeenCalledWith("9"));
    expect(await screen.findByText("Payment type 9 deleted.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Name for payment type 9")).not.toBeInTheDocument();
  });

  it("payment types: a line of its own needs a name", async () => {
    renderPage("/account/chart-of-accounts?tab=payments");
    await userEvent.selectOptions(
      await screen.findByLabelText("Kind of payment for number 8"), "own",
    );
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/Give payment type 8 a name/)).toBeInTheDocument();
    expect(saveStoreBookAccounts).not.toHaveBeenCalled();
  });

  it("the steps ask a store with an empty list how its customers pay", async () => {
    fetchAccounts.mockResolvedValue(page({ payment_types: [] }));
    renderPage();
    expect(await screen.findByText("Say how your customers pay (cash, card, EBT…)."))
      .toBeInTheDocument();
  });

  it("payment types read in Spanish", async () => {
    setLanguage("es");
    renderPage("/account/chart-of-accounts?tab=payments");
    expect(await screen.findByRole("tab", { name: "Formas de pago", selected: true })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["pay.", "coa."])).toEqual([]);
  });
});

// ── Custom fields (owner, 2026-12-29) ──────────────────────────

const FIELDS = ["custom_fields.update"];
const ACCOUNTS = ["chart_of_accounts.update"];
const tabNames = () => screen.getAllByRole("tab").map((t) => t.textContent);

describe("Chart of accounts: Custom fields", () => {
  it("custom fields: the tab is there only for who holds its box", async () => {
    signInAs({ also: FIELDS });
    renderPage();
    await screen.findByText("Grocery");
    expect(tabNames()).toEqual([
      "Departments", "Payment types", "Custom fields", "Expense categories",
    ]);
    expect(fetchLines).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("tab", { name: "Custom fields" }));
    expect(await screen.findByRole("group", { name: "In" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Out" })).toBeInTheDocument();
    expect(screen.queryByText("Grocery")).toBeNull();
  });

  it("custom fields: without its box the link opens Departments and asks for nothing", async () => {
    signInAs({ permissions: ACCOUNTS });
    renderPage("/account/chart-of-accounts?tab=fields");
    await screen.findByText("Grocery");
    expect(tabNames()).toEqual(["Departments", "Payment types"]);
    expect(fetchLines).not.toHaveBeenCalled();
  });

  it("custom fields: with only its box it is the one tab, and the departments are not asked for", async () => {
    signInAs({ permissions: FIELDS });
    renderPage();
    expect(await screen.findByRole("button", { name: "+ Add field" })).toBeInTheDocument();
    expect(tabNames()).toEqual(["Custom fields"]);
    expect(fetchAccounts).not.toHaveBeenCalled();
  });

  it("custom fields: a store without the register's day close has only this tab", async () => {
    features = ["module_day_close"];
    signInAs({ permissions: [...ACCOUNTS, ...FIELDS] });
    renderPage("/account/chart-of-accounts?tab=payments");
    expect(await screen.findByRole("button", { name: "+ Add field" })).toBeInTheDocument();
    expect(tabNames()).toEqual(["Custom fields"]);
    expect(fetchAccounts).not.toHaveBeenCalled();
  });

  it("custom fields: the server's 404 leaves the tab when the switches are not known", async () => {
    features = undefined;
    fetchAccounts.mockRejectedValue(new ApiError(404, "Not found", null));
    signInAs({ permissions: [...ACCOUNTS, ...FIELDS] });
    renderPage();
    expect(await screen.findByRole("button", { name: "+ Add field" })).toBeInTheDocument();
    expect(tabNames()).toEqual(["Custom fields"]);
  });

  it("without the day close and without the box it says it is not switched on", async () => {
    features = ["module_day_close"];
    signInAs({ permissions: ACCOUNTS });
    renderPage();
    expect(await screen.findByText("Not switched on for this store")).toBeInTheDocument();
    expect(screen.queryByRole("tab")).toBeNull();
    expect(fetchAccounts).not.toHaveBeenCalled();
  });

  it("custom fields: a department not saved yet is still there after a look at the tab", async () => {
    signInAs({ also: FIELDS });
    renderPage();
    const where = "Where Lottery Paid Out shows on the Daily book";
    await userEvent.selectOptions(await screen.findByLabelText(where), "in");
    await userEvent.click(screen.getByRole("tab", { name: "Custom fields" }));
    await screen.findByRole("button", { name: "+ Add field" });
    await userEvent.click(screen.getByRole("tab", { name: "Departments" }));
    expect(await screen.findByLabelText(where)).toHaveValue("in");
  });

  it("custom fields: departments that cannot be read do not hide the tab", async () => {
    fetchAccounts.mockRejectedValue(new ApiError(500, "Server error", null));
    signInAs({ also: FIELDS });
    renderPage();
    await userEvent.click(await screen.findByRole("tab", { name: "Custom fields" }));
    expect(await screen.findByRole("button", { name: "+ Add field" })).toBeInTheDocument();
  });
});
