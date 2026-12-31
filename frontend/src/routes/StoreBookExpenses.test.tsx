import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import StoreBookExpenses from "./StoreBookExpenses";
import type { Expense, ExpenseOption } from "../api/expenses";
import { setLanguage } from "../i18n";
import { setDisplayTimezone } from "../lib/datetime";
import { callsTo, mockFetch, type MockHandler } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { renderRoute, signInAs } from "../test/renderRoute";
import { pickFilter } from "../test/filters";

// The Daily book's Expenses tab (owner, 2026-12-30: "daily entry karte
// ha woo P&L mein toh koi entry nahi karte"). Each case is a row of
// api/Modules/RetailPL/SCENARIOS.md.

const row = (
  id: number, slug: string, name: string, amount_cents: number, over: Partial<Expense> = {},
): Expense => ({
  id, day: "2026-12-05", section: "expense", slug, name, amount_cents,
  paid_by: "check", note: "", version: "a1", ...over,
});
const OPTIONS: ExpenseOption[] = [
  { slug: "rec_1", name: "Rent", section: "expense" },
  { slug: "rec_2", name: "Electricity", section: "expense" },
  { slug: "goods", name: "", section: "expense" },
  { slug: "fuel", name: "", section: "expense" },
  { slug: "rec_7", name: "ATM commission", section: "income" },
  { slug: "lottery", name: "", section: "income" },
];
const ROWS: Expense[] = [
  row(4, "rec_1", "Rent", 250_000, { note: "December, building" }),
  row(5, "rec_2", "Electricity", 41_250, { paid_by: "bank", day: "2026-12-12" }),
  // Typed before "How did you pay?" was asked, on a name since deleted.
  row(6, "rec_9", "Plumber", 9_000, { paid_by: null }),
  row(7, "rec_7", "ATM commission", 6_000, { section: "income", paid_by: "bank" }),
];
const HOME = "/store-book/expenses";
const DEC = `${HOME}?year=2026&month=12`;

const routes = (rows = ROWS, over: Record<string, MockHandler> = {}) => ({
  "GET /api/v2/expenses": { body: { rows, options: OPTIONS } },
  "POST /api/v2/expenses": { status: 201, body: { ok: true } },
  "PUT /api/v2/expenses/4": { body: { ok: true } },
  "PUT /api/v2/expenses/6": { body: { ok: true } },
  "DELETE /api/v2/expenses/4": { body: { ok: true } },
  ...over,
});
const show = (at = DEC) => renderRoute(<StoreBookExpenses />, { path: HOME, at });
/** The words of a list's rows (its cards for a phone are drawn too, by
 *  CSS alone: read the table). */
const listOf = (at = 0) => within(screen.getAllByRole("table")[at]);
const names = (at = 0) => [...screen.getAllByRole("table")[at].querySelectorAll("tbody tr")]
  .map((r) => r.querySelectorAll("td")[1].textContent);
const openAdd = async () => {
  await userEvent.click((await screen.findAllByRole("button", { name: "+ Add expense" }))[0]);
  return within(await screen.findByRole("dialog", { name: "Add expense" }));
};

beforeEach(() => signInAs());
afterEach(() => {
  vi.useRealTimers();
  setLanguage("en");
});

describe("the Daily book's Expenses tab", () => {
  it("lists the month's expenses and other income, each with its total", async () => {
    const calls = mockFetch(routes());
    show();
    await screen.findAllByText("Electricity");
    expect(calls[0].path).toBe("/api/v2/expenses?month=2026-12");
    expect(screen.getByRole("heading", { level: 1, name: "Daily book" })).toBeInTheDocument();
    expect(names()).toEqual(["Rent", "Electricity", "Plumber"]);
    expect(names(1)).toEqual(["ATM commission"]);
    expect(screen.getByText("$3,002.50")).toBeInTheDocument();
    expect(screen.getAllByText("$60.00").length).toBeGreaterThan(0);
    // The one nobody was asked about shows a dash, not a guess.
    const plumber = within(listOf().getByText("Plumber").closest("tr") as HTMLElement);
    expect(plumber.getAllByText("—")).toHaveLength(2);
    // An Admin's Delete is off until the platform gives it.
    expect(screen.queryByRole("button", { name: /Delete/ })).not.toBeInTheDocument();
  });

  it("adds a bill: what for, how much, which day, how it was paid", async () => {
    const calls = mockFetch(routes());
    show("/store-book/expenses?year=2026&month=11");
    const form = await openAdd();
    // Another month's list starts on that month's last day.
    expect(form.getByLabelText(/^Date/)).toHaveValue("2026-11-30");
    // Its own names, and none of the other list's.
    const what = form.getByLabelText(/What was it for/);
    const offered = within(what).getAllByRole("option").map((o) => o.textContent);
    expect(offered).toEqual(expect.arrayContaining([
      "Rent", "Electricity", "Goods bought for the store", "Fuel bought",
    ]));
    expect(offered).not.toContain("ATM commission");
    await userEvent.selectOptions(what, "Rent");
    await userEvent.type(form.getByLabelText(/^Amount/), "4350.15");
    fireEvent.change(form.getByLabelText(/^Date/), { target: { value: "2026-12-01" } });
    await userEvent.click(form.getByRole("button", { name: "Bank" }));
    await userEvent.type(form.getByLabelText(/^Note/), "  building  ");
    await userEvent.click(form.getByRole("button", { name: "Add expense" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/expenses")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/expenses")[0].body).toEqual({
      section: "expense", day: "2026-12-01", slug: "rec_1", new_name: "",
      amount_cents: 435_015, paid_by: "bank", note: "building",
    });
    // The list goes to the month the money went to.
    await waitFor(() => expect(callsTo(calls, "GET /api/v2/expenses").at(-1)?.path)
      .toBe("/api/v2/expenses?month=2026-12"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("adds other income with its own words and names", async () => {
    const calls = mockFetch(routes());
    show();
    await userEvent.click(await screen.findByRole("button", { name: "+ Add other income" }));
    const form = within(await screen.findByRole("dialog", { name: "Add other income" }));
    const what = form.getByLabelText(/Where did it come from/);
    expect(within(what).getAllByRole("option").map((o) => o.textContent))
      .toEqual(expect.arrayContaining(["ATM commission", "Lottery commission"]));
    await userEvent.selectOptions(what, "Lottery commission");
    await userEvent.type(form.getByLabelText(/^Amount/), "90");
    await userEvent.click(form.getByRole("button", { name: "Other cash" }));
    await userEvent.click(form.getByRole("button", { name: "Add other income" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/expenses")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/expenses")[0].body)
      .toMatchObject({ section: "income", slug: "lottery", amount_cents: 9_000, paid_by: "cash" });
  });

  it("types a name the store does not have yet, like Water", async () => {
    const calls = mockFetch(routes());
    show();
    const form = await openAdd();
    await userEvent.click(form.getByRole("button", { name: "+ Add category" }));
    const name = form.getByLabelText(/Name of the new category/);
    expect(name).toHaveFocus();
    await userEvent.type(name, "Water");
    await userEvent.type(form.getByLabelText(/^Amount/), "70");
    await userEvent.click(form.getByRole("button", { name: "Card" }));
    await userEvent.click(form.getByRole("button", { name: "Add expense" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/expenses")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/expenses")[0].body)
      .toMatchObject({ slug: "", new_name: "Water", amount_cents: 7_000 });
  });

  it("says who can add a name", async () => {
    signInAs({ without: ["expense_categories.update"] });
    mockFetch(routes());
    show();
    const form = await openAdd();
    expect(form.queryByRole("button", { name: "+ Add category" })).not.toBeInTheDocument();
    expect(form.getByText("Not in the list? Ask your store’s Admin to add it.")).toBeInTheDocument();
  });

  it("says where a vendor's invoice and a fuel invoice go", async () => {
    mockFetch(routes(ROWS, {
      "GET /api/v2/auth/session-status": {
        body: { features: ["module_price_book", "fuel_book"] },
      },
    }));
    show();
    const form = await openAdd();
    const what = form.getByLabelText(/What was it for/);
    await userEvent.selectOptions(what, "Goods bought for the store");
    expect(form.getByText(/vendor’s invoice goes on Purchases/)).toBeInTheDocument();
    await userEvent.selectOptions(what, "Fuel bought");
    expect(form.getByText(/fuel invoice goes on Fuel → Invoices/)).toBeInTheDocument();
  });

  it("names no page the store does not have", async () => {
    mockFetch(routes(ROWS, {
      "GET /api/v2/auth/session-status": { body: { features: ["module_day_close"] } },
    }));
    show();
    const form = await openAdd();
    const what = form.getByLabelText(/What was it for/);
    for (const kind of ["Goods bought for the store", "Fuel bought"]) {
      await userEvent.selectOptions(what, kind);
      expect(form.queryByText(/goes on (Purchases|Fuel)/)).not.toBeInTheDocument();
    }
  });

  it("stops a wrong year beside the date", async () => {
    const calls = mockFetch(routes());
    show();
    const form = await openAdd();
    await userEvent.selectOptions(form.getByLabelText(/What was it for/), "Rent");
    await userEvent.type(form.getByLabelText(/^Amount/), "10");
    await userEvent.click(form.getByRole("button", { name: "Check" }));
    const date = form.getByLabelText(/^Date/);
    const add = form.getByRole("button", { name: "Add expense" });
    for (const [typed, says] of [
      ["2126-12-05", "This date cannot be right. Check the year."],
      ["0026-12-05", "Pick a date."],
      ["12/05/2026", "Pick a date."],
    ]) {
      fireEvent.change(date, { target: { value: typed } });
      await userEvent.click(add);
      expect(form.getByText(says)).toBeInTheDocument();
    }
    expect(callsTo(calls, "POST /api/v2/expenses")).toHaveLength(0);
    fireEvent.change(date, { target: { value: "2026-12-05" } });
    await userEvent.click(add);
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/expenses")).toHaveLength(1));
  });

  it("says beside each box what is missing", async () => {
    const calls = mockFetch(routes());
    show();
    const form = await openAdd();
    const add = form.getByRole("button", { name: "Add expense" });
    await userEvent.click(add);
    expect(form.getByText("Pick what the money was for.")).toBeInTheDocument();
    expect(form.getByText("Type an amount above zero.")).toBeInTheDocument();
    expect(form.getByText("Pick how it was paid.")).toBeInTheDocument();
    // A name of only spaces is no name.
    await userEvent.click(form.getByRole("button", { name: "+ Add category" }));
    await userEvent.type(form.getByLabelText(/Name of the new category/), "   ");
    await userEvent.type(form.getByLabelText(/^Amount/), "10");
    await userEvent.click(add);
    expect(form.getByText("Type a name.")).toBeInTheDocument();
    // Only the way it was paid left: that box is where the keyboard goes.
    await userEvent.type(form.getByLabelText(/Name of the new category/), "Water");
    fireEvent.change(form.getByLabelText(/^Date/), { target: { value: "" } });
    await userEvent.click(add);
    expect(form.getByText("Pick a date.")).toBeInTheDocument();
    fireEvent.change(form.getByLabelText(/^Date/), { target: { value: "2026-12-02" } });
    await userEvent.click(add);
    expect(form.getByRole("button", { name: "Check" })).toHaveFocus();
    expect(callsTo(calls, "POST /api/v2/expenses")).toHaveLength(0);
  });

  it("sends one expense for a double click", async () => {
    let answer: (r: { status: number; body: unknown }) => void = () => {};
    const calls = mockFetch(routes(ROWS, {
      "POST /api/v2/expenses": () => new Promise((done) => { answer = done; }),
    }));
    show();
    const form = await openAdd();
    await userEvent.selectOptions(form.getByLabelText(/What was it for/), "Rent");
    await userEvent.type(form.getByLabelText(/^Amount/), "5");
    await userEvent.click(form.getByRole("button", { name: "Check" }));
    const add = form.getByRole("button", { name: "Add expense" });
    await userEvent.dblClick(add);
    // A slow second click, and Enter in a box.
    await userEvent.click(add);
    fireEvent.submit(add.closest("form") as HTMLFormElement);
    expect(callsTo(calls, "POST /api/v2/expenses")).toHaveLength(1);
    answer({ status: 201, body: { ok: true } });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(callsTo(calls, "POST /api/v2/expenses")).toHaveLength(1);
  });

  it("changes one from its row, and keeps what was typed when it is refused", async () => {
    const calls = mockFetch(routes(ROWS, {
      "PUT /api/v2/expenses/4": { status: 409, body: {
        detail: "This one was changed meanwhile. Open it again to see it as it is now.",
      } },
    }));
    show();
    await screen.findAllByText("Electricity");
    await userEvent.click(listOf().getByText("Rent"));
    const form = within(await screen.findByRole("dialog", { name: "Edit expense" }));
    expect(form.getByRole("button", { name: "Check" })).toHaveAttribute("aria-pressed", "true");
    const amount = form.getByLabelText(/^Amount/);
    await userEvent.clear(amount);
    await userEvent.type(amount, "2600");
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByRole("alert")).toHaveTextContent("This one was changed meanwhile.");
    expect(callsTo(calls, "PUT /api/v2/expenses/4")[0].body)
      .toMatchObject({ slug: "rec_1", amount_cents: 260_000, version: "a1" });
    expect(amount).toHaveValue("2,600.00");
  });

  it("keeps a deleted name and an unasked way of paying on an old one", async () => {
    const calls = mockFetch(routes());
    show();
    await screen.findAllByText("Electricity");
    const plumber = within(listOf().getByText("Plumber").closest("tr") as HTMLElement);
    await userEvent.click(plumber.getByRole("button", { name: "Edit" }));
    const form = within(await screen.findByRole("dialog", { name: "Edit expense" }));
    expect(form.getByLabelText(/What was it for/)).toHaveDisplayValue("Plumber");
    await userEvent.type(form.getByLabelText(/^Note/), "sink");
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/expenses/6")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/expenses/6")[0].body)
      .toMatchObject({ slug: "rec_9", paid_by: null, note: "sink" });
  });

  it("asks before it deletes, and says what happens to the P&L", async () => {
    signInAs({ also: ["expenses.delete"] });
    const calls = mockFetch(routes());
    show();
    await screen.findAllByText("Electricity");
    const rent = within(listOf().getByText("Rent").closest("tr") as HTMLElement);
    await userEvent.click(rent.getByRole("button", { name: "Delete" }));
    const ask = within(await screen.findByRole("dialog", { name: "Delete Rent, $2,500.00?" }));
    expect(ask.getByText("It comes off this list and off the Retail P&L.")).toBeInTheDocument();
    expect(callsTo(calls, "DELETE /api/v2/expenses/4")).toHaveLength(0);
    await userEvent.click(ask.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, "DELETE /api/v2/expenses/4")).toHaveLength(1));
    await waitFor(() => expect(callsTo(calls, "GET /api/v2/expenses").length).toBeGreaterThan(1));
  });

  it("opens the popup on the day it is at the store", async () => {
    // 8:30 in the evening of Dec 30 in Austin: Dec 31 in London.
    vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date("2026-12-31T02:30:00Z") });
    setDisplayTimezone("America/Chicago");
    mockFetch(routes());
    show(HOME);
    const form = await openAdd();
    expect(form.getByLabelText(/^Date/)).toHaveValue("2026-12-30");
  });

  it("says what to do in a month with nothing", async () => {
    mockFetch(routes([]));
    show();
    expect(await screen.findByText("No expenses in December yet")).toBeInTheDocument();
    expect(screen.getByText(/Add the rent, the light bill/)).toBeInTheDocument();
    expect(screen.getByText("No other income in December yet")).toBeInTheDocument();
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    expect(screen.queryByText("Total expenses")).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "+ Add expense" }).length).toBeGreaterThan(0);
    cleanup();
    // Someone who cannot add is not told to.
    signInAs({ without: ["expenses.create"] });
    mockFetch(routes([]));
    show();
    expect(await screen.findByText("No expenses in December yet")).toBeInTheDocument();
    expect(screen.queryByText(/Add the rent/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add/ })).not.toBeInTheDocument();
  });

  it("finds by note, by name and by how it was paid", async () => {
    mockFetch(routes());
    show();
    const search = await screen.findByRole("searchbox");
    await userEvent.type(search, "building");
    await waitFor(() => expect(names()).toEqual(["Rent"]));
    // The totals stay the month's, and so does the other list.
    expect(screen.getByText("$3,002.50")).toBeInTheDocument();
    expect(names(1)).toEqual(["ATM commission"]);
    await userEvent.clear(search);
    await waitFor(() => expect(names()).toHaveLength(3));
    await pickFilter("Expense", "Electricity");
    await waitFor(() => expect(names()).toEqual(["Electricity"]));
    await pickFilter("How paid", "Check");
    expect(await screen.findByText("No expenses match")).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Remove filter: Expense: Electricity" }),
    );
    await waitFor(() => expect(names()).toEqual(["Rent"]));
  });

  it("opens on the name a link asks for", async () => {
    mockFetch(routes());
    const { unmount } = show(`${DEC}&category=rec_2`);
    await screen.findAllByText("Electricity");
    expect(names()).toEqual(["Electricity"]);
    unmount();
    // One with nothing this month says so, by its name.
    mockFetch(routes(ROWS.filter((r) => r.slug !== "rec_2")));
    show(`${DEC}&category=rec_2`);
    expect(await screen.findByText("No expenses match")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove filter: Expense: Electricity" })).toBeInTheDocument();
  });

  it("a name nobody knows filters nothing", async () => {
    mockFetch(routes(ROWS.filter((r) => r.slug !== "rec_9")));
    show(`${DEC}&category=rec_9`);
    await screen.findAllByText("Electricity");
    expect(names()).toEqual(["Rent", "Electricity"]);
    expect(screen.getByRole("button", { name: "Filters" })).toBeInTheDocument();
  });

  /** One more expense, saved through the popup. */
  const addRent = async (day = "2026-12-20") => {
    const form = await openAdd();
    await userEvent.selectOptions(form.getByLabelText(/What was it for/), "Rent");
    await userEvent.type(form.getByLabelText(/^Amount/), "10");
    fireEvent.change(form.getByLabelText(/^Date/), { target: { value: day } });
    await userEvent.click(form.getByRole("button", { name: "Card" }));
    await userEvent.click(form.getByRole("button", { name: "Add expense" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  };

  describe.each([
    ["another name", "category=rec_2", "2026-12-20"],
    ["another way of paying", "paid=check", "2026-12-20"],
    ["words it does not have", "q=building", "2026-12-20"],
    ["another month as well", "category=rec_2", "2027-01-04"],
  ])("a filter for %s", (_, filter, day) => {
    it("shows what was just saved, whatever the filter", async () => {
      const calls = mockFetch(routes());
      show(`${DEC}&${filter}`);
      await screen.findByRole("searchbox");
      expect(names().length).toBeLessThan(3);
      await addRent(day);
      await waitFor(() => expect(names()).toEqual(["Rent", "Electricity", "Plumber"]));
      expect(callsTo(calls, "GET /api/v2/expenses").at(-1)?.path)
        .toBe(`/api/v2/expenses?month=${day.slice(0, 7)}`);
    });
  });

  it("keeps a filter the saved one matches", async () => {
    const calls = mockFetch(routes());
    show(`${DEC}&category=rec_1`);
    await screen.findByRole("searchbox");
    await addRent();
    // The list is read again, and the address had its time to change.
    await waitFor(() => expect(callsTo(calls, "GET /api/v2/expenses")).toHaveLength(2));
    await act(() => new Promise((done) => { setTimeout(done, 50); }));
    expect(names()).toEqual(["Rent"]);
    expect(screen.getByRole("button", { name: "Remove filter: Expense: Rent" })).toBeInTheDocument();
  });

  it("waits for the list before it offers Add", async () => {
    let answer: (r: { body: unknown }) => void = () => {};
    mockFetch(routes(ROWS, {
      "GET /api/v2/expenses": () => new Promise((done) => { answer = done; }),
    }));
    show();
    expect(await screen.findByRole("button", { name: "+ Add expense" })).toBeDisabled();
    answer({ body: { rows: ROWS, options: OPTIONS } });
    await waitFor(() => expect(screen.getByRole("button", { name: "+ Add expense" })).toBeEnabled());
  });

  it("steps through the months in the address", async () => {
    const calls = mockFetch(routes());
    show("/store-book/expenses?year=2026&month=1");
    await screen.findAllByText("Electricity");
    await userEvent.click(screen.getByRole("button", { name: "Previous month" }));
    await waitFor(() => expect(calls.at(-1)?.path).toBe("/api/v2/expenses?month=2025-12"));
    // Both tabs stay on the month that is open.
    await waitFor(() => expect(screen.getByRole("tab", { name: "Daily" }))
      .toHaveAttribute("href", "/store-book?year=2025&month=12"));
    await userEvent.click(screen.getByRole("button", { name: "Next month" }));
    await waitFor(() => expect(screen.getByRole("tab", { name: "Expenses" }))
      .toHaveAttribute("href", "/store-book/expenses?year=2026&month=1"));
  });

  it("lets someone who may only read open a row", async () => {
    signInAs({ without: ["expenses.create", "expenses.update"] });
    mockFetch(routes());
    show();
    await screen.findAllByText("Electricity");
    expect(screen.queryByRole("button", { name: /^\+ Add/ })).not.toBeInTheDocument();
    await userEvent.click(listOf().getByText("Rent"));
    const form = within(await screen.findByRole("dialog", { name: "Expense" }));
    expect(form.getByLabelText(/^Amount/)).toBeDisabled();
    expect(form.getByLabelText(/^Note/)).toHaveValue("December, building");
    expect(form.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("offers Retry when the list did not load", async () => {
    let tries = 0;
    mockFetch(routes(ROWS, {
      "GET /api/v2/expenses": () => {
        tries += 1;
        return tries === 1 ? { status: 500, body: {} } : { body: { rows: ROWS, options: OPTIONS } };
      },
    }));
    show();
    await userEvent.click(await screen.findByRole("button", { name: /Retry|Try again/ }));
    expect((await screen.findAllByText("Electricity")).length).toBeGreaterThan(0);
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    signInAs({ also: ["expenses.delete"] });
    mockFetch(routes());
    show();
    await screen.findAllByText("Electricity");
    expect(englishLeftovers(document.body, ["exp.", "sb.tab."])).toEqual([]);
    await userEvent.click(screen.getAllByRole("button", { name: "+ Agregar gasto" })[0]);
    await screen.findByRole("dialog", { name: "Agregar gasto" });
    expect(englishLeftovers(document.body, ["exp.", "sb.tab."])).toEqual([]);
  });
});
