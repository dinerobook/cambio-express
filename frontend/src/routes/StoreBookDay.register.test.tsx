import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import StoreBookDay from "./StoreBookDay";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { setCurrentIdentity } from "../lib/auth";
import { setDisplayTimezone } from "../lib/datetime";
import { signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";
import { tipText } from "../test/tips";

// The register's day close on the store daily book:
//   - opening a day whose register figures the sheet has not taken
//     takes them, with no button to press (never on a locked day,
//     never for someone who cannot edit);
//   - the register's figure shows under every line it fills (0.00
//     when it sent nothing), with a tick while the box still holds it
//     and a "not equal" mark plus "Use" once somebody changed the
//     box; a line it never fills shows nothing;
//   - a box is saved only when it was typed in, and an answer from
//     the server never wipes a box that is being typed in.

const DAY = "2026-09-14";

const fetchDay = vi.fn();
const pullStoreBookRegister = vi.fn();
const updateStoreBookDay = vi.fn();
const restoreStoreBookField = vi.fn();
const updateStoreBookLine = vi.fn();

// The real hook's cache key, fed by `fetchDay`, so what the page
// stores after a save / pull / restore is what it then renders.
vi.mock("../api/storebook", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/storebook")>()),
  useStoreBookDay: (day: string) => useQuery({
    queryKey: ["storebook", "day", 1, day],
    queryFn: () => fetchDay(day),
  }),
  pullStoreBookRegister: (...a: unknown[]) => pullStoreBookRegister(...a),
  updateStoreBookDay: (...a: unknown[]) => updateStoreBookDay(...a),
  restoreStoreBookField: (...a: unknown[]) => restoreStoreBookField(...a),
  updateStoreBookLine: (...a: unknown[]) => updateStoreBookLine(...a),
}));


const LAYOUT = [
  {
    column: "sales", label: "In",
    sections: [
      { key: "lottery", label: "Lottery", fields: [
        { key: "lottery_sales", label: "Lottery sales" },
        { key: "lotto_sales", label: "Lotto sales" },
      ] },
      { key: "money_order", label: "Money order", fields: [
        { key: "money_order", label: "Money order" },
        { key: "money_order_fee", label: "Money order fee" },
      ] },
      { key: "fuel_sales", label: "Fuel Sales", fields: [
        { key: "fuel_amount", label: "Fuel" },
      ] },
      { key: "check_fees", label: "Check fees", fields: [
        { key: "check_fees", label: "Check fees" },
      ] },
    ],
  },
  {
    column: "tenders", label: "Out",
    sections: [
      { key: "cards", label: "Cards", fields: [{ key: "cards", label: "Cards" }] },
    ],
  },
];

const REGISTER = {
  has_data: true, ready: true, pending: false, problem: "",
  period_start: "2026-09-13T23:59:45", period_end: "2026-09-14T23:59:18",
  received_at: "2026-09-16T05:01:00", unmapped: [], unplaced: [],
  department_split: {}, period_count: 1,
  sales_check: null, card_brands: [], chevron_rewards_cents: 0,
  lines: [
    "lottery_sales", "lotto_sales", "money_order", "money_order_fee",
    "check_fees", "cards", "fuel_amount",
  ],
};

const ZERO = {
  lottery_sales: 0, lotto_sales: 0, money_order: 0, money_order_fee: 0,
  check_fees: 0, cards: 0, fuel_amount: 0,
};
// What the register reported, and the sheet once it has taken it.
const FROM_REGISTER = {
  lottery_sales: 30_000, lotto_sales: 8_000, money_order: 40_000,
  money_order_fee: 300, check_fees: 0, cards: 55_000, fuel_amount: 12_000,
};

function sheet(over: Record<string, unknown> = {}) {
  return {
    store_id: 1, entry_date: DAY, values: ZERO,
    originals: {}, typed_zeros: [], notes: "", layout: LAYOUT, is_locked: false,
    locked_at: null, updated_at: null,
    totals: { sales_cents: 0, tenders_cents: 0, deposit_cents: 0, over_short_cents: 0 },
    register_day: REGISTER, previous_closing: null, cash_invoices: null,
    ...over,
  };
}
const TAKEN = sheet({
  values: FROM_REGISTER, originals: FROM_REGISTER,
});
const PENDING = sheet({ register_day: { ...REGISTER, pending: true } });

const VIEWER = {
  ...TEST_ADMIN, role: "employee", permissions: ["day_close.read"],
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[`/store-book/day?date=${DAY}`]}>
          <StoreBookDay />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  fetchDay.mockReset();
  pullStoreBookRegister.mockReset();
  updateStoreBookDay.mockReset();
  restoreStoreBookField.mockReset();
  updateStoreBookLine.mockReset();
});

describe("Store daily book: when the register day ran", () => {
  afterEach(() => setDisplayTimezone(null));

  // "" is a store with no timezone saved.
  it.each(["", "America/Chicago", "Asia/Karachi"])(
    "shows the period on the register's own clock", async (zone) => {
      setDisplayTimezone(zone);
      fetchDay.mockResolvedValue(TAKEN);
      renderPage();
      expect(await screen.findByText(/Sep 13, 11:59 PM to Sep 14, 11:59 PM/)).toBeInTheDocument();
    },
  );
});

describe("Store daily book: a line that is off", () => {
  const OFF = sheet({ register_day: { ...REGISTER, unplaced: [
    { kind: "line", code: "cards", name: "Cards", amount_cents: 55_000 },
  ] } });

  it("is switched on where its money is named, and the day takes it", async () => {
    signInAs({ also: ["custom_fields.update"] });
    fetchDay.mockResolvedValue(OFF);
    updateStoreBookLine.mockResolvedValue({ lines: [], ready: [] });
    pullStoreBookRegister.mockResolvedValue(TAKEN);
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Switch on Cards" }));
    await waitFor(() => expect(pullStoreBookRegister).toHaveBeenCalledWith(DAY));
    expect(updateStoreBookLine).toHaveBeenCalledWith("cards", { hidden: false });
    // Nothing on the Chart of accounts could have done it.
    expect(screen.queryByRole("link", { name: "Chart of accounts" })).toBeNull();
    setCurrentIdentity(TEST_ADMIN as never);
  });

  it("is only named to a person without the Custom fields box", async () => {
    // Departments and Payment types are another box.
    for (const who of [VIEWER, TEST_ADMIN]) {
      setCurrentIdentity(who as never);
      fetchDay.mockResolvedValue(OFF);
      const { unmount } = renderPage();
      expect(await screen.findByText("Cards (switched off)")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Switch on Cards" })).toBeNull();
      unmount();
    }
    setCurrentIdentity(TEST_ADMIN as never);
  });

  it("no field is added or changed on the Daily book, whoever looks", async () => {
    signInAs({ also: ["custom_fields.update", "custom_fields.delete"] });
    fetchDay.mockResolvedValue(sheet({}));
    renderPage();
    expect(await screen.findByLabelText("Lottery sales")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /\b(line|field)s?\b/i })).toBeNull();
    setCurrentIdentity(TEST_ADMIN as never);
  });

  it("a person with only the Custom fields box gets no link to place a department", async () => {
    signInAs({ without: ["chart_of_accounts.update"], also: ["custom_fields.update"] });
    fetchDay.mockResolvedValue(sheet({ register_day: { ...REGISTER, unplaced: [
      { kind: "department", code: "50", name: "Phone cards", amount_cents: 1_500 },
      { kind: "payment_type", code: "8", name: "", amount_cents: 500 },
    ] } }));
    renderPage();
    expect(await screen.findByText(/Phone cards/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Chart of accounts" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Set up payment types" })).toBeNull();
    setCurrentIdentity(TEST_ADMIN as never);
  });
});

describe("Store daily book: opening balance", () => {
  const layout = [{
    column: "sales", label: "In",
    sections: [{ key: "opening_balance", label: "Opening Balance", fields: [
      { key: "opening_balance", label: "Opening Balance" },
    ] }],
  }];
  const opening = (cents: number, over: Record<string, unknown> = {}) => sheet({
    layout, values: { opening_balance: cents },
    register_day: { ...REGISTER, lines: [] },
    previous_closing: { entry_date: "2026-09-13", cents: 50_000 },
    ...over,
  });

  it("shows the last closing cash and puts it in only when asked", async () => {
    fetchDay.mockResolvedValue(opening(0));
    updateStoreBookDay.mockResolvedValue(opening(50_000));
    renderPage();
    expect(await screen.findByText(/^Closing Cash .*: \$500\.00$/)).toBeInTheDocument();
    // Never filled by itself: a person counted, a person says so.
    expect(updateStoreBookDay).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: /^Use: Closing Cash/ }));
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenCalledWith(
      DAY, { values: { opening_balance: 50_000 } },
    ));
    expect(await screen.findByRole("img", { name: "The same." })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Use/ })).not.toBeInTheDocument();
  });

  it("offers no button on a locked day, and nothing with no day before", async () => {
    fetchDay.mockResolvedValue(opening(0, { is_locked: true }));
    const { unmount } = renderPage();
    expect(await screen.findByText(/^Closing Cash .*: \$500\.00$/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Use/ })).not.toBeInTheDocument();
    unmount();
    fetchDay.mockResolvedValue(opening(0, { previous_closing: null }));
    renderPage();
    await screen.findByLabelText("Opening Balance");
    expect(screen.queryByText(/^Closing Cash/)).not.toBeInTheDocument();
  });
});

describe("Store daily book: Cash Purchases", () => {
  const LINE = "paid_out_purchases";
  const layout = [LAYOUT[0], {
    column: "tenders", label: "Out",
    sections: [{ key: "paid_out", label: "Paid Out", fields: [
      { key: "paid_out_expenses", label: "Expenses" },
      { key: LINE, label: "Cash Purchases" },
    ] }],
  }];
  /** The box, what the register rang and what the invoices come to. */
  const day = (
    box: number, register: number | null, invoices: number | null,
    over: Record<string, unknown> = {},
  ) => sheet({
    layout, values: { ...ZERO, paid_out_expenses: 0, [LINE]: box },
    originals: register == null ? {} : { [LINE]: register },
    cash_invoices: invoices == null ? null : { cents: invoices, count: 2, line: LINE },
    register_day: { ...REGISTER, lines: register == null ? [] : [LINE] },
    ...over,
  });
  const show = async (data: unknown) => {
    fetchDay.mockResolvedValue(data);
    renderPage();
    return screen.findByLabelText("Cash Purchases");
  };
  const uses = () => screen.queryAllByRole("button", { name: /^Use: / }).map(
    (b) => b.getAttribute("aria-label"));

  it("shows the invoices paid in cash under the box that holds them", async () => {
    expect(await show(day(115_100, null, 115_100))).toHaveValue("1,151.00");
    expect(screen.getByText("2 cash invoices $1,151.00")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "The same." })).toBeInTheDocument();
    expect(uses()).toEqual([]);
  });

  it("a deleted field that holds the cash purchases shows the invoices", async () => {
    // The built-in line is not on this day: the field is that line.
    const data = day(0, null, 115_100);
    const theirs = "line:9";
    await show({
      ...data,
      layout: [{ ...layout[0], sections: [{
        key: "store_lines", label: "Your Lines",
        fields: [{ key: theirs, label: "Cash Purchases" }],
      }] }],
      values: { ...data.values, [theirs]: 40_000 },
      originals: { [theirs]: 20_000 },
      cash_invoices: { cents: 115_100, count: 2, line: theirs },
      register_day: { ...REGISTER, lines: [theirs] },
    });
    expect(uses()).toEqual(["Use: Register $200.00", "Use: 2 cash invoices $1,151.00"]);
    expect(screen.getByText("1 changed by hand")).toBeInTheDocument();
    updateStoreBookDay.mockResolvedValue(data);
    await userEvent.click(screen.getByRole("button", { name: /^Use: 2 cash invoices/ }));
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenCalledWith(
      DAY, { values: { [theirs]: 115_100 } }));
  });

  it("the larger of the two is there by itself: the other is no change of a person's", async () => {
    await show(day(120_000, 120_000, 115_100));
    expect(screen.getByRole("img", { name: "Matches the register." })).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: "Different." })).toBeNull();
    expect(uses()).toEqual(["Use: 2 cash invoices $1,151.00"]);
  });

  it("the same where the invoices are the larger", async () => {
    await show(day(115_100, 100_000, 115_100));
    expect(screen.getByText("Register $1,000.00")).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: "Different from the register." })).toBeNull();
    expect(screen.queryByText("1 changed by hand")).toBeNull();
    expect(screen.getByText("Matches the register")).toBeInTheDocument();
    expect(uses()).toEqual(["Use: Register $1,000.00"]);
  });

  it("a number somebody typed differs from both, and either can be taken", async () => {
    await show(day(90_000, 100_000, 115_100));
    expect(screen.getByRole("img", { name: "Different from the register." })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Different." })).toBeInTheDocument();
    expect(screen.getByText("1 changed by hand")).toBeInTheDocument();
    updateStoreBookDay.mockResolvedValue(day(115_100, 100_000, 115_100));
    await userEvent.click(screen.getByRole("button", { name: /^Use: 2 cash invoices/ }));
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenCalledWith(
      DAY, { values: { [LINE]: 115_100 } },
    ));
  });

  it("taking $0.00 is a typed 0 only where something else would be there by itself", async () => {
    // Two invoices, one of them given back: together nothing.
    await show(day(90_000, null, 0));
    updateStoreBookDay.mockResolvedValue(day(0, null, 0));
    await userEvent.click(screen.getByRole("button", { name: /^Use: 2 cash invoices/ }));
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenLastCalledWith(
      DAY, { values: { [LINE]: null } },
    ));
    cleanup();
    await show(day(90_000, 100_000, 0));
    updateStoreBookDay.mockResolvedValue(day(0, 100_000, 0, { typed_zeros: [LINE] }));
    await userEvent.click(screen.getByRole("button", { name: /^Use: 2 cash invoices/ }));
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenLastCalledWith(
      DAY, { values: { [LINE]: 0 } },
    ));
  });

  it("the box is described by both figures under it", async () => {
    const box = await show(day(115_100, 100_000, 115_100));
    expect(box).toHaveAccessibleDescription(/\$1,000\.00.*2 cash invoices \$1,151\.00/);
  });

  it("emptied it takes what comes by itself; a 0 is typed, also before anything came", async () => {
    const box = await show(day(0, null, null));
    expect(screen.queryByText(/cash invoice/)).toBeNull();
    updateStoreBookDay.mockResolvedValue(day(0, null, null, { typed_zeros: [LINE] }));
    await userEvent.type(box, "0");
    await userEvent.tab();
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenLastCalledWith(
      DAY, { values: { [LINE]: 0 } },
    ));
    updateStoreBookDay.mockResolvedValue(day(115_100, null, 115_100));
    await userEvent.clear(box);
    await userEvent.tab();
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenLastCalledWith(
      DAY, { values: { [LINE]: null } },
    ));
    expect(await screen.findByText("2 cash invoices $1,151.00")).toBeInTheDocument();
    expect(box).toHaveValue("1,151.00");
  });

  it("a locked day says what the invoices are, and takes nothing", async () => {
    await show(day(100_000, null, 115_100, { is_locked: true }));
    expect(screen.getByText("2 cash invoices $1,151.00")).toBeInTheDocument();
    expect(uses()).toEqual([]);
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    fetchDay.mockResolvedValue(day(115_100, 100_000, 115_100));
    renderPage();
    expect(await screen.findByLabelText("Compras en efectivo")).toBeInTheDocument();
    expect(screen.getByText("2 facturas en efectivo $1,151.00")).toBeInTheDocument();
    setLanguage("en");
  });
});

describe("Store daily book: a line kept out of the total", () => {
  it("shows refunds without adding them into the Sales column", async () => {
    const layout = [
      LAYOUT[0],
      {
        column: "tenders", label: "Out",
        sections: [
          { key: "taken_off_sales", label: "Taken Off Sales", fields: [
            { key: "refunds", label: "Refunds", default_off: true, in_total: false },
          ] },
          { key: "cards", label: "Cards", fields: [{ key: "cards", label: "Cards" }] },
        ],
      },
    ];
    fetchDay.mockResolvedValue(sheet({
      layout, register_day: null,
      values: { ...ZERO, lottery_sales: 10_000, cards: 4_000, refunds: 2_500 },
    }));
    renderPage();
    expect(await screen.findByLabelText("Refunds")).toHaveValue("25.00");
    expect(screen.getByText("Not in the total")).toBeInTheDocument();
    // Tenders: cards 40.00 only; refunds 25.00 is not added.
    expect(screen.getByText("$40.00")).toBeInTheDocument();
    expect(screen.getByText("$100.00")).toBeInTheDocument();
  });
});

describe("Store daily book: taking the register's day close", () => {
  it("takes the register's numbers as the day opens, with nothing to press", async () => {
    fetchDay.mockResolvedValue(PENDING);
    pullStoreBookRegister.mockResolvedValue(TAKEN);
    renderPage();
    expect(await screen.findByText("Register $300.00")).toBeInTheDocument();
    expect(pullStoreBookRegister).toHaveBeenCalledTimes(1);
    expect(pullStoreBookRegister).toHaveBeenCalledWith(DAY);
    expect(screen.getByLabelText("Lottery sales")).toHaveValue("300.00");
    // The page did it by itself: no toast about it.
    expect(screen.queryByText("Register numbers updated.")).not.toBeInTheDocument();
  });

  it("does not ask again when the sheet already has them", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    renderPage();
    await screen.findByText("Register $300.00");
    expect(pullStoreBookRegister).not.toHaveBeenCalled();
  });

  // Nobody pressed anything, so no toast; but the strip says the
  // numbers are not there and how to try again (2026-12-17).
  it("tries once, with no toast, and says so in the register strip when it fails", async () => {
    fetchDay.mockResolvedValue(PENDING);
    pullStoreBookRegister.mockRejectedValue(new Error("read only"));
    renderPage();
    await screen.findByText("Register Day Close");
    await waitFor(() => expect(pullStoreBookRegister).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Couldn't take the register's numbers — press Refresh."))
      .toBeInTheDocument();
    expect(screen.queryByText("Could not take the register's numbers.")).not.toBeInTheDocument();
    expect(pullStoreBookRegister).toHaveBeenCalledTimes(1);
  });

  it("drops the note once Refresh takes the numbers", async () => {
    fetchDay.mockResolvedValue(PENDING);
    pullStoreBookRegister.mockRejectedValueOnce(new Error("busy")).mockResolvedValue(TAKEN);
    const user = userEvent.setup();
    renderPage();
    const note = "Couldn't take the register's numbers — press Refresh.";
    expect(await screen.findByText(note)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByText("Register numbers updated.")).toBeInTheDocument();
    expect(screen.queryByText(note)).not.toBeInTheDocument();
  });

  it("leaves a locked day alone and says how to take them", async () => {
    fetchDay.mockResolvedValue(sheet({
      is_locked: true, locked_at: `${DAY}T20:00:00`,
      register_day: { ...REGISTER, pending: true },
    }));
    renderPage();
    expect(await screen.findByText(/Unlock the day to take them/)).toBeInTheDocument();
    expect(pullStoreBookRegister).not.toHaveBeenCalled();
  });

  it("leaves it to an editor when the person can only look", async () => {
    setCurrentIdentity(VIEWER);
    fetchDay.mockResolvedValue(PENDING);
    renderPage();
    expect(await screen.findByText(/someone who can edit the daily book opens it/))
      .toBeInTheDocument();
    expect(pullStoreBookRegister).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Lottery sales")).toBeDisabled();
  });

  it("takes them again from Refresh, and says so", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    pullStoreBookRegister.mockResolvedValue(TAKEN);
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(pullStoreBookRegister).toHaveBeenCalledWith(DAY));
    expect(await screen.findByText("Register numbers updated.")).toBeInTheDocument();
  });

  it("says when the register sent only shift closes", async () => {
    fetchDay.mockResolvedValue(sheet({
      register_day: {
        ...REGISTER, has_data: false, ready: false, problem: "shifts",
        period_start: null, period_end: null,
      },
    }));
    renderPage();
    expect(await screen.findByText(/sent only shift closes for this day/))
      .toBeInTheDocument();
    // Nothing was read, so no line claims the register said 0.00.
    expect(screen.queryByText("Register $0.00")).not.toBeInTheDocument();
    expect(pullStoreBookRegister).not.toHaveBeenCalled();
  });

  it("shows a shortage in red and says the closing cash is missing", async () => {
    const note = "Closing Cash not typed yet";
    fetchDay.mockResolvedValue(TAKEN);
    const { unmount } = renderPage();
    const said = await screen.findByText(note);
    // The same colour as the calendar's (owner, 2026-12-24).
    expect(within(said.parentElement!).getByText(/^-\$/))
      .toHaveStyle({ color: "var(--db-negative)" });
    unmount();
    const layout = LAYOUT.map((c) => (c.column !== "tenders" ? c : {
      ...c, sections: [...c.sections, { key: "cash", label: "Cash", fields: [
        { key: "closing_cash", label: "Closing Cash" },
      ] }],
    }));
    fetchDay.mockResolvedValue({ ...TAKEN, layout });
    const empty = renderPage();
    // What should be there, with no "not equal" mark on an empty box.
    const hint = await screen.findByText(/^Expected \$/);
    expect(within(hint.parentElement!).queryByRole("img")).not.toBeInTheDocument();
    empty.unmount();
    fetchDay.mockResolvedValue({
      ...TAKEN, layout, values: { ...FROM_REGISTER, closing_cash: 100 },
    });
    const typed = renderPage();
    const wrong = await screen.findByText(/^Expected \$/);
    expect(within(wrong.parentElement!).getByRole("img")).toBeInTheDocument();
    expect(screen.queryByText(note)).not.toBeInTheDocument();
    typed.unmount();
    // A lock is not a count: the note stays.
    fetchDay.mockResolvedValue({ ...TAKEN, is_locked: true });
    renderPage();
    expect(await screen.findByText(note)).toBeInTheDocument();
  });

  // The per-register "Registers" section was taken off the day
  // (owner, 2026-11-23): the page ends with the sheet and the notes.
  it("has no Registers section", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    renderPage();
    await screen.findByLabelText("Lottery sales");
    expect(screen.queryByRole("heading", { name: /Registers/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ Add close" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Import from register" }))
      .not.toBeInTheDocument();
  });

  // A department on no line is put on one on the Chart of accounts
  // page's Departments tab, a payment type on its Payment types tab.
  it("links to the chart of accounts for a department on no line", async () => {
    fetchDay.mockResolvedValue(sheet({
      values: FROM_REGISTER, originals: FROM_REGISTER,
      register_day: { ...REGISTER, unplaced: [
        { kind: "department", code: "50", name: "Phone cards", amount_cents: 1_500 },
      ] },
    }));
    renderPage();
    expect(await screen.findByRole("link", { name: "Chart of accounts" }))
      .toHaveAttribute("href", "/account/chart-of-accounts");
  });

  it("links a payment type on no line to the Payment types tab", async () => {
    fetchDay.mockResolvedValue(sheet({
      values: FROM_REGISTER, originals: FROM_REGISTER,
      register_day: { ...REGISTER, unplaced: [
        { kind: "payment_type", code: "8", name: "", amount_cents: 500 },
      ] },
    }));
    renderPage();
    expect(await screen.findByRole("link", { name: "Set up payment types" }))
      .toHaveAttribute("href", "/account/chart-of-accounts?tab=payments");
    expect(screen.queryByRole("link", { name: "Chart of accounts" }))
      .not.toBeInTheDocument();
  });

  it("shows nothing about the register for a store without the feed", async () => {
    fetchDay.mockResolvedValue(sheet({ register_day: null }));
    renderPage();
    await screen.findByLabelText("Lottery sales");
    expect(screen.queryByText("Register Day Close")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Refresh" })).not.toBeInTheDocument();
  });
});

describe("Store daily book: the register's figure under a line", () => {
  it("marks a line that still holds the register's number", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    renderPage();
    const caption = (await screen.findByText("Register $300.00")).parentElement!;
    expect(within(caption).getByRole("img", { name: "Matches the register." }))
      .toBeInTheDocument();
    expect(within(caption).queryByRole("button")).not.toBeInTheDocument();
    // Read out with the box it belongs to.
    expect(screen.getByLabelText("Lottery sales"))
      .toHaveAttribute("aria-describedby", caption.id);
    expect(screen.getByText("Matches the register")).toBeInTheDocument();
  });

  it("marks a changed line and counts it, as soon as it is typed", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    const user = userEvent.setup();
    renderPage();
    const box = await screen.findByLabelText("Lottery sales");
    await user.clear(box);
    await user.type(box, "310");
    const caption = screen.getByText("Register $300.00").parentElement!;
    expect(within(caption).getByRole("img", { name: "Different from the register." }))
      .toBeInTheDocument();
    expect(screen.getByText("1 changed by hand")).toBeInTheDocument();
  });

  it("takes the register's number back with Use", async () => {
    fetchDay.mockResolvedValue(sheet({
      values: { ...FROM_REGISTER, lottery_sales: 31_000 },
      originals: FROM_REGISTER,
    }));
    restoreStoreBookField.mockResolvedValue(TAKEN);
    const user = userEvent.setup();
    renderPage();
    await user.click(
      await screen.findByRole("button", { name: "Use: Register $300.00" }),
    );
    await waitFor(() =>
      expect(restoreStoreBookField).toHaveBeenCalledWith(DAY, "lottery_sales"));
    await waitFor(() =>
      expect(screen.getByLabelText("Lottery sales")).toHaveValue("300.00"));
    expect(screen.queryByRole("button", { name: /^Use/ })).not.toBeInTheDocument();
  });

  // Owner, 2026-12-24: an empty box takes the register's figure; what a
  // person typed stays, a 0 too.
  it("an emptied box asks for the register's figure and shows it", async () => {
    const typedOver = sheet({
      values: { ...FROM_REGISTER, lottery_sales: 31_000 }, originals: FROM_REGISTER,
    });
    fetchDay.mockResolvedValue(typedOver);
    updateStoreBookDay.mockResolvedValue(TAKEN);
    const user = userEvent.setup();
    renderPage();
    const box = await screen.findByLabelText("Lottery sales");
    await user.clear(box);
    await user.tab();
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenCalledWith(
      DAY, { values: { lottery_sales: null } }));
    await waitFor(() => expect(box).toHaveValue("300.00"));
  });

  it("a typed 0 is sent as 0, stays 0.00 and can go back with Use", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    updateStoreBookDay.mockResolvedValue(sheet({
      values: { ...FROM_REGISTER, lottery_sales: 0 }, originals: FROM_REGISTER,
      typed_zeros: ["lottery_sales"],
    }));
    const user = userEvent.setup();
    renderPage();
    const box = await screen.findByLabelText("Lottery sales");
    await user.clear(box);
    await user.type(box, "0");
    expect(box).toHaveValue("0");
    await user.tab();
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenCalledWith(
      DAY, { values: { lottery_sales: 0 } }));
    await waitFor(() => expect(box).toHaveValue("0.00"));
    expect(screen.getByRole("button", { name: "Use: Register $300.00" }))
      .toBeInTheDocument();
    // Going through it without typing changes nothing.
    await user.click(box);
    await user.tab();
    expect(updateStoreBookDay).toHaveBeenCalledTimes(1);
    expect(box).toHaveValue("0.00");
    // 0.50 begins with a 0.
    await user.clear(box);
    await user.type(box, "0.50");
    expect(box).toHaveValue("0.50");
  });

  it("shows $0.00 under a line the register filled with nothing", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    renderPage();
    await screen.findByLabelText("Check fees");
    const caption = screen.getByText("Register $0.00").parentElement!;
    expect(within(caption).getByRole("img", { name: "Matches the register." }))
      .toBeInTheDocument();
  });

  it("shows $0.00 when the register sent nothing, with no Use", async () => {
    // The register's day has not come in: no figure on any line.
    fetchDay.mockResolvedValue(sheet({
      register_day: { ...REGISTER, has_data: false, ready: false },
    }));
    const user = userEvent.setup();
    renderPage();
    const box = await screen.findByLabelText("Check fees");
    expect(screen.getAllByText("Register $0.00")).toHaveLength(7);
    await user.type(box, "9");
    const caption = screen.getByLabelText("Check fees")
      .getAttribute("aria-describedby")!;
    const figure = document.getElementById(caption)!;
    expect(within(figure).getByRole("img", { name: "Different from the register." }))
      .toBeInTheDocument();
    // Nothing came, so there is nothing to take back.
    expect(within(figure).queryByRole("button")).not.toBeInTheDocument();
  });

  it("shows nothing under a line the register never fills", async () => {
    fetchDay.mockResolvedValue(sheet({
      register_day: {
        ...REGISTER, lines: REGISTER.lines.filter((k) => k !== "check_fees"),
      },
    }));
    const user = userEvent.setup();
    renderPage();
    const box = await screen.findByLabelText("Check fees");
    await user.type(box, "9");
    expect(box).not.toHaveAttribute("aria-describedby");
    expect(screen.getAllByText("Register $0.00")).toHaveLength(6);
  });

  it("shows no register figures for a store without the feed", async () => {
    fetchDay.mockResolvedValue(sheet({ register_day: null }));
    renderPage();
    await screen.findByLabelText("Check fees");
    expect(screen.queryByText(/^Register \$/)).not.toBeInTheDocument();
  });

  it("drops a group's heading when it would only repeat its one line", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    renderPage();
    await screen.findByLabelText("Check fees");
    // "Check fees" is the line's name; the group has no second copy.
    expect(screen.getAllByText("Check fees")).toHaveLength(1);
    // "Money order" holds two lines, so it keeps its heading, and
    // the heading names the group.
    expect(screen.getAllByText("Money order")).toHaveLength(2);
    expect(screen.getByRole("group", { name: "Money order" })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Check fees" })).not.toBeInTheDocument();
  });
});

describe("Store daily book: expected closing cash", () => {
  // Owner, 2026-12-15: Closing Cash is what a person counted; the
  // cash the day needs to balance shows under it, never in it.
  const WITH_CASH = [
    {
      column: "sales", label: "In",
      sections: [
        { key: "opening_balance", label: "Opening Balance", fields: [
          { key: "opening_balance", label: "Opening Balance" },
        ] },
        { key: "sales", label: "Sales", fields: [
          { key: "taxable_sales", label: "Taxable" },
        ] },
      ],
    },
    {
      column: "tenders", label: "Out",
      sections: [
        { key: "closing_cash", label: "Closing Cash", fields: [
          { key: "closing_cash", label: "Closing Cash" },
        ] },
        { key: "cards", label: "Cards", fields: [{ key: "cards", label: "Cards" }] },
      ],
    },
  ];

  it("shows what the drawer should hold and follows the typing", async () => {
    fetchDay.mockResolvedValue(sheet({
      layout: WITH_CASH, register_day: null,
      values: { opening_balance: 20_000, taxable_sales: 100_000, closing_cash: 54_000, cards: 60_000 },
    }));
    const user = userEvent.setup();
    renderPage();
    const box = await screen.findByLabelText("Closing Cash");
    // In 1,200 − cards 600 = 600 expected; 540 counted (60 short).
    expect(screen.getByText("Expected $600.00")).toBeInTheDocument();
    expect(box).toHaveAttribute("aria-describedby");
    // Typing a card figure moves what the drawer should hold.
    const cards = screen.getByLabelText("Cards");
    await user.clear(cards);
    await user.type(cards, "650");
    expect(await screen.findByText("Expected $550.00")).toBeInTheDocument();
    // Never put into the box, and nothing to press.
    expect((box as HTMLInputElement).value).toMatch(/^540(\.00)?$/);
    expect(screen.queryByRole("button", { name: /Use/ })).not.toBeInTheDocument();
  });
});

describe("Store daily book: department sums beside Taxable and Non Tax", () => {
  // Owner, 2026-12-15: the figures come from the tax report; a button
  // shows what the departments add up to, and never replaces them.
  const SPLIT_LAYOUT = [{
    column: "sales", label: "In",
    sections: [{ key: "sales", label: "Sales", fields: [
      { key: "taxable_sales", label: "Taxable" },
      { key: "non_taxable_sales", label: "Non Tax" },
      { key: "sales_tax", label: "Sales Tax" },
    ] }],
  }];
  const SPLIT_VALUES = { taxable_sales: 49_700, non_taxable_sales: 4_000, sales_tax: 4_100 };

  it("shows the department sums on the button and hides them again", async () => {
    fetchDay.mockResolvedValue(sheet({
      layout: SPLIT_LAYOUT, values: SPLIT_VALUES, originals: SPLIT_VALUES,
      register_day: {
        ...REGISTER, lines: ["taxable_sales", "non_taxable_sales", "sales_tax"],
        department_split: { taxable_sales: 50_000, non_taxable_sales: 4_000 },
      },
    }));
    const user = userEvent.setup();
    renderPage();
    const button = await screen.findByRole("button", { name: "Show department sums" });
    expect(screen.queryByText(/^Departments \$/)).not.toBeInTheDocument();
    await user.click(button);
    expect(screen.getByText("Departments $500.00")).toBeInTheDocument();
    expect(screen.getByText("Departments $40.00")).toBeInTheDocument();
    // The boxes keep the tax report's figures.
    expect((screen.getByLabelText("Taxable") as HTMLInputElement).value).toMatch(/^497/);
    await user.click(screen.getByRole("button", { name: "Hide department sums" }));
    expect(screen.queryByText("Departments $500.00")).not.toBeInTheDocument();
  });

  it("has no button when the day is not split by the tax report", async () => {
    fetchDay.mockResolvedValue(sheet({
      layout: SPLIT_LAYOUT, values: SPLIT_VALUES,
      register_day: { ...REGISTER, department_split: {} },
    }));
    renderPage();
    await screen.findByLabelText("Taxable");
    expect(screen.queryByRole("button", { name: "Show department sums" })).not.toBeInTheDocument();
  });
});

describe("Store daily book: two register closes on one day", () => {
  it("says the closes were added together", async () => {
    fetchDay.mockResolvedValue(sheet({
      values: FROM_REGISTER, originals: FROM_REGISTER,
      register_day: { ...REGISTER, period_count: 2 },
    }));
    renderPage();
    expect(await screen.findByText(/2 register closes fall on this day/)).toBeInTheDocument();
  });

  it("says nothing for one close", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    renderPage();
    await screen.findByLabelText("Cards");
    expect(screen.queryByText(/register closes fall on this day/)).not.toBeInTheDocument();
  });
});

describe("Store daily book: what the register could not place", () => {
  it("lists a payment type that sits on no line", async () => {
    fetchDay.mockResolvedValue(sheet({
      values: FROM_REGISTER, originals: FROM_REGISTER,
      register_day: {
        ...REGISTER,
        unplaced: [{ kind: "payment_type", code: "8", name: "", amount_cents: 732 }],
      },
    }));
    renderPage();
    expect(await screen.findByText("On no line:")).toBeInTheDocument();
    expect(screen.getByText("Payment type 8")).toBeInTheDocument();
    expect(screen.getByText("$7.32")).toBeInTheDocument();
  });

  it("names the departments to set up when the day could not be filled", async () => {
    fetchDay.mockResolvedValue(sheet({
      register_day: {
        ...REGISTER, ready: false, problem: "departments",
        unmapped: [{
          kind: "department", code: "3", name: "Lottery Paid In",
          amount_cents: 30_000,
        }],
      },
    }));
    renderPage();
    expect(await screen.findByText(/departments that are not set up yet/))
      .toBeInTheDocument();
    expect(screen.getByText("3 · Lottery Paid In")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set up departments" }))
      .toHaveAttribute("href", "/account/departments");
    // It sold, so no box may say the register had $0.00.
    expect(screen.queryByText("Register $0.00")).not.toBeInTheDocument();
    expect(pullStoreBookRegister).not.toHaveBeenCalled();
  });

  it("says so when the register has sent nothing for the day", async () => {
    fetchDay.mockResolvedValue(sheet({
      register_day: {
        ...REGISTER, has_data: false, ready: false,
        period_start: null, period_end: null, received_at: null,
      },
    }));
    renderPage();
    expect(await screen.findByText(/No day close from the register/))
      .toBeInTheDocument();
  });
});

// A line the store added itself (Chart of accounts → Lines) comes in
// the layout as its own section, named as the store named it, and
// saves under its key like any other box.
describe("Store daily book: the store's own lines", () => {
  it("shows the store's own line with no heading of its own and saves it by its key", async () => {
    const withOwn = (values: Record<string, number>) => sheet({
      layout: [
        LAYOUT[0],
        {
          ...LAYOUT[1],
          sections: [
            ...LAYOUT[1].sections,
            { key: "store_lines", label: "Your Lines", fields: [
              { key: "line:8", label: "EBT" },
              { key: "line:9", label: "Givable" },
            ] },
          ],
        },
      ],
      values: { ...FROM_REGISTER, "line:8": 0, "line:9": 0, ...values },
      originals: FROM_REGISTER,
    });
    fetchDay.mockResolvedValue(withOwn({}));
    updateStoreBookDay.mockResolvedValue(withOwn({ "line:8": 4_000 }));
    const user = userEvent.setup();
    renderPage();
    const ebt = await screen.findByLabelText("EBT");
    expect(screen.queryByText("Your Lines")).not.toBeInTheDocument();
    await user.type(ebt, "40");
    await user.tab();
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenCalledTimes(1));
    expect(updateStoreBookDay).toHaveBeenCalledWith(DAY, { values: { "line:8": 4_000 } });
  });
});

describe("Store daily book: the fuel line", () => {
  it("is one row named Fuel Sales, with no heading over it", async () => {
    fetchDay.mockResolvedValue(sheet({
      layout: [{ column: "sales", label: "In", sections: [
        { key: "fuel_sales", label: "Fuel Sales", fields: [
          { key: "fuel_amount", label: "Fuel Sales" },
        ] },
      ] }],
    }));
    renderPage();
    expect(await screen.findByLabelText("Fuel Sales")).toBeInTheDocument();
    expect(screen.getAllByText("Fuel Sales")).toHaveLength(1);
    expect(screen.queryByText("Amount")).not.toBeInTheDocument();
    // One box, the money: the gallons are on the Fuel book (owner,
    // 2026-12-28).
    expect(screen.queryByText("gal")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Gallons")).not.toBeInTheDocument();
  });
});

describe("Store daily book: saving a line", () => {
  it("saves a box only when it was typed in", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    updateStoreBookDay.mockResolvedValue(sheet({
      values: { ...FROM_REGISTER, cards: 56_000 }, originals: FROM_REGISTER,
    }));
    const user = userEvent.setup();
    renderPage();
    const lottery = await screen.findByLabelText("Lottery sales");
    // Tabbing through boxes changes nothing and saves nothing.
    await user.click(lottery);
    await user.tab();
    await user.tab();
    expect(updateStoreBookDay).not.toHaveBeenCalled();

    const cards = screen.getByLabelText("Cards");
    await user.clear(cards);
    await user.type(cards, "560");
    await user.tab();
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenCalledTimes(1));
    expect(updateStoreBookDay).toHaveBeenCalledWith(DAY, { values: { cards: 56_000 } });
    expect(await screen.findByText(/^Saved /)).toBeInTheDocument();
  });

  // A failed save used to leave "Saved" up (2026-12-17).
  it("says Not saved when a save fails, and sends the box again with the next save", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    updateStoreBookDay
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue(sheet({
        values: { ...FROM_REGISTER, cards: 56_000, lotto_sales: 9_500 },
        originals: FROM_REGISTER,
      }));
    const user = userEvent.setup();
    renderPage();
    const cards = await screen.findByLabelText("Cards");
    await user.clear(cards);
    await user.type(cards, "560");
    await user.tab();
    // A toast says why; the toolbar no longer says Saved.
    expect(await screen.findByText("Could not save.")).toBeInTheDocument();
    expect(screen.getByText("Not saved")).toBeInTheDocument();
    expect(screen.queryByText(/^Saved /)).not.toBeInTheDocument();
    expect(cards).toHaveValue("560.00");

    const lotto = screen.getByLabelText("Lotto sales");
    await user.clear(lotto);
    await user.type(lotto, "95");
    await user.tab();
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenCalledTimes(2));
    // The box that did not save goes with the next one.
    expect(updateStoreBookDay).toHaveBeenLastCalledWith(DAY, {
      values: { lotto_sales: 9_500, cards: 56_000 },
    });
    expect(await screen.findByText(/^Saved /)).toBeInTheDocument();
    expect(screen.queryByText("Not saved")).not.toBeInTheDocument();

    // Saved now: a third save sends only its own box.
    updateStoreBookDay.mockClear();
    const lottery = screen.getByLabelText("Lottery sales");
    await user.clear(lottery);
    await user.type(lottery, "310");
    await user.tab();
    await waitFor(() => expect(updateStoreBookDay).toHaveBeenCalledTimes(1));
    expect(updateStoreBookDay).toHaveBeenCalledWith(DAY, {
      values: { lottery_sales: 31_000 },
    });
  });

  it("does not wipe a box being typed in when another box's save answers", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    let answer: (v: unknown) => void = () => {};
    updateStoreBookDay.mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    const user = userEvent.setup();
    renderPage();
    const lottery = await screen.findByLabelText("Lottery sales");
    await user.clear(lottery);
    await user.type(lottery, "310");
    // On to the next box while the save is still on its way…
    const lotto = screen.getByLabelText("Lotto sales");
    await user.click(lotto);
    await user.clear(lotto);
    await user.type(lotto, "95");
    // …and the save answers with what the server had: Lotto $80.00.
    answer(sheet({
      values: { ...FROM_REGISTER, lottery_sales: 31_000 },
      originals: FROM_REGISTER,
    }));
    expect(await screen.findByText(/^Saved /)).toBeInTheDocument();
    expect(lotto).toHaveValue("95");
    expect(lottery).toHaveValue("310.00");
  });
});

describe("Store daily book: lines worked out by the chart of accounts", () => {
  it("shows a formula's figure read only, and a hidden column out of the cash count", async () => {
    const layout = [
      {
        column: "sales", label: "In",
        sections: [
          { key: "store_lines", label: "Your Lines", fields: [
            { key: "line:1", label: "Lottery" },
            { key: "line:2", label: "Total in", worked: true, in_total: false },
          ] },
        ],
      },
      {
        column: "hidden", label: "Hidden (P&L only)",
        sections: [
          { key: "store_lines", label: "Your Lines", fields: [
            { key: "line:3", label: "Commission", worked: true },
          ] },
        ],
      },
    ];
    fetchDay.mockResolvedValue(sheet({
      layout, register_day: null,
      values: { "line:1": 271_300, "line:2": 271_300, "line:3": 16_278 },
    }));
    renderPage();
    const total = await screen.findByLabelText("Total in");
    expect(total).toBeDisabled();
    expect(total).toHaveValue("2,713.00");
    expect(screen.getByLabelText("Commission")).toBeDisabled();
    expect(screen.getAllByText("Worked out")).toHaveLength(2);
    expect(screen.getByText("Not in the cash count")).toBeInTheDocument();
    // Sales counts Lottery only: the subtotal is out of the total.
    expect(screen.getAllByText("$2,713.00").length).toBeGreaterThan(0);
  });
});


describe("Store daily book: what the day's transactions say", () => {
  const BRANDS = {
    line: "cards", total_cents: 18_000, register_cents: 55_000,
    difference_cents: -37_000,
    rows: [
      { group: "visa", name: "Visa", amount_cents: 10_000, count: 1 },
      { group: "debit", name: "Debit", amount_cents: 2_000, count: 3 },
      { group: "fleet", name: "WEX", amount_cents: 6_000, count: 2 },
    ],
  };

  it("opens Cards into its brands, read only, with the difference", async () => {
    fetchDay.mockResolvedValue(sheet({
      values: FROM_REGISTER, originals: FROM_REGISTER,
      register_day: { ...REGISTER, card_brands: [BRANDS] },
    }));
    const user = userEvent.setup();
    renderPage();
    const toggle = await screen.findByText("Show card brands");
    await user.click(toggle);
    expect(screen.getByText("Hide card brands")).toBeInTheDocument();
    expect(screen.getByText("Visa · 1 payment")).toBeInTheDocument();
    expect(screen.getByText("Debit · 3 payments")).toBeInTheDocument();
    expect(screen.getByText("Fleet: WEX · 2 payments")).toBeInTheDocument();
    expect(screen.getByText("Total Of The Brands")).toBeInTheDocument();
    expect(screen.getByText("Difference From The Register ($550.00)")).toBeInTheDocument();
    expect(screen.getByText("-$370.00")).toBeInTheDocument();
    // The box keeps the register's figure.
    expect((screen.getByLabelText("Cards") as HTMLInputElement).value).toMatch(/^550/);
  });

  it("has no brand list or Chevron line without them", async () => {
    fetchDay.mockResolvedValue(TAKEN);
    renderPage();
    await screen.findByLabelText("Cards");
    expect(screen.queryByText("Show card brands")).not.toBeInTheDocument();
    expect(screen.queryByText("Chevron Rewards (Owed Back)")).not.toBeInTheDocument();
  });

  it("shows Chevron Rewards owed back, in no total", async () => {
    fetchDay.mockResolvedValue(sheet({
      register_day: { ...REGISTER, chevron_rewards_cents: 1_234 },
    }));
    renderPage();
    expect(await screen.findByText("Chevron Rewards (Owed Back)")).toBeInTheDocument();
    expect(screen.getByText("$12.34")).toBeInTheDocument();
    expect(screen.getByText("Not in the total.")).toBeInTheDocument();
    expect(tipText(screen.getByText("Chevron Rewards (Owed Back)"))).toMatch(/Chevron pays back/);
  });

  it("says whether the transactions add up to the register's sales", async () => {
    fetchDay.mockResolvedValue(sheet({
      register_day: {
        ...REGISTER,
        sales_check: {
          entry_date: DAY, transactions_cents: 1_699_000, register_cents: 1_700_000,
        },
      },
    }));
    renderPage();
    expect(await screen.findByText(
      "Transactions $16,990.00 · Daily book $17,000.00 · difference $10.00",
    )).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Different from the register." })).toBeInTheDocument();
  });
});
