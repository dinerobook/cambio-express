import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import FuelPayments from "./FuelPayments";
import { setLanguage } from "../i18n";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { englishLeftovers } from "../test/i18n";

// Fuel payments (owner, 2026-12-15): due = unpaid invoices − the card
// money the jobber holds (every card, inside and at the pump, less an
// optional fee) + fees of their own. A payment ticks what it settles.

const INVOICE = {
  id: 7, invoice_date: "2026-11-11", payee: "Acme Fuel", invoice_no: "IN-100200", bol_no: "",
  total_cents: 2_123_250, gallons: 7450,
  lines: [{ grade_id: 1, grade_name: "Regular", net_gallons: 7450, amount_cents: 2_123_250, cost_per_gallon_cents: 285 }],
};
const OPEN = {
  invoices: [INVOICE],
  cards: [
    { day: "2026-11-11", code: "3", name: "Credit", gross_cents: 48_500, fee_cents: 0, net_cents: 48_500, fee_locked: false },
    { day: "2026-11-11", code: "202", name: "Out side credit", gross_cents: 97_000, fee_cents: 0, net_cents: 97_000, fee_locked: false },
  ],
  fees: [{ id: 4, day: "2026-12-09", fee_cents: 3_200, note: "Monthly fee" }],
  invoices_cents: 2_123_250, cards_cents: 145_500, fees_cents: 3_200,
  due_cents: 2_123_250 - 145_500 + 3_200,
};
const PAYMENTS = { rows: [], total: 0, page: 1, total_pages: 1 };

function routes(over: Record<string, unknown> = {}) {
  return {
    "GET /api/v2/fuel/payments/open": { body: OPEN },
    "GET /api/v2/fuel/payments": { body: PAYMENTS },
    "POST /api/v2/fuel/payments": { status: 201, body: { payment: {
      id: 1, pay_date: "2026-11-12", payee: "", ref_no: "", bank: "", amount_cents: 0,
      invoice_count: 1, card_count: 1, fee_count: 0,
    } } },
    "PUT /api/v2/fuel/payments/card-fee": { body: OPEN },
    ...over,
  };
}

/** The button on top; an empty list has it in its middle too. */
const addPayment = async () => (await screen.findAllByRole("button", { name: "+ Add payment" }))[0];

afterEach(() => setLanguage("en"));

describe("Fuel payments", () => {
  it("shows what is open and what the store owes", async () => {
    mockFetch(routes());
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    expect(await screen.findByText("$19,809.50")).toBeInTheDocument();
    expect(screen.getByText("Credit (3)")).toBeInTheDocument();
    expect(screen.getByText("Out side credit (202)")).toBeInTheDocument();
    expect(screen.getByText("Monthly fee")).toBeInTheDocument();
  });

  it("says what a payment settled, without the kinds it did not hold", async () => {
    mockFetch(routes({ "GET /api/v2/fuel/payments": { body: { ...PAYMENTS, total: 1, rows: [{
      id: 1, pay_date: "2026-11-12", payee: "", ref_no: "", bank: "", amount_cents: 100,
      invoice_count: 1, card_count: 1, fee_count: 0,
    }] } } }));
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    expect(await screen.findByText("1 invoice, 1 card amount")).toBeInTheDocument();
  });

  it("records a payment of what was ticked, and the amount follows the ticks", async () => {
    const calls = mockFetch(routes());
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    await userEvent.click(await addPayment());
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("checkbox", { name: /invoice IN-100200/ }));
    await userEvent.click(dialog.getByRole("checkbox", { name: /Out side credit/ }));
    expect(dialog.getByText("Payment amount: $20,262.50")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Add payment" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/fuel/payments")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/fuel/payments")[0].body).toMatchObject({
      invoice_ids: [7], cards: [{ day: "2026-11-11", code: "202" }], fee_ids: [],
      // What was on screen: the server refuses it when it changed since.
      amount_cents: 2_026_250,
    });
  });

  it("shows the new open items when what was ticked changed", async () => {
    const calls = mockFetch(routes({ "POST /api/v2/fuel/payments": {
      status: 409, body: { detail: "What this payment settles has changed since you opened it. Look at the new amount, then save again." },
    } }));
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    await userEvent.click(await addPayment());
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("checkbox", { name: /invoice IN-100200/ }));
    const before = callsTo(calls, "GET /api/v2/fuel/payments/open").length;
    await userEvent.click(dialog.getByRole("button", { name: "Add payment" }));
    expect(await dialog.findByText(/^What this payment settles has changed/)).toBeInTheDocument();
    await waitFor(() => expect(
      callsTo(calls, "GET /api/v2/fuel/payments/open").length,
    ).toBeGreaterThan(before));
  });

  it("ticks a whole section with one button", async () => {
    const calls = mockFetch(routes());
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    await userEvent.click(await addPayment());
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Tick all" }));
    expect(dialog.getByRole("checkbox", { name: /Credit/ })).toBeChecked();
    expect(dialog.getByRole("checkbox", { name: /Out side credit/ })).toBeChecked();
    expect(dialog.getByRole("button", { name: "Untick all" })).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Add payment" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/fuel/payments")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/fuel/payments")[0].body).toMatchObject({
      cards: [{ day: "2026-11-11", code: "3" }, { day: "2026-11-11", code: "202" }],
    });
  });

  it("calls a card by its name, and says why a paid day's rest has no fee", async () => {
    mockFetch(routes({ "GET /api/v2/fuel/payments/open": { body: { ...OPEN, cards: [
      { ...OPEN.cards[0], fee_locked: true }, OPEN.cards[1],
    ] } } }));
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    expect(await screen.findByText("Came after it was paid")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Set the fee for .*Credit \(3\)/ }));
    const dialog = within(await screen.findByRole("dialog", { name: /Credit \(3\)/ }));
    expect(dialog.getByText(/already paid/)).toBeInTheDocument();
    expect(dialog.queryByRole("textbox")).toBeNull();
  });

  it("asks before deleting a fee of its own", async () => {
    signInAs({ also: ["fuel_invoices.delete"] });
    const calls = mockFetch(routes({ "DELETE /api/v2/fuel/payments/fees/4": { body: OPEN } }));
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    const row = within((await screen.findByText("Monthly fee")).closest("tr") as HTMLElement);
    await userEvent.click(row.getByRole("button", { name: "Delete" }));
    expect(callsTo(calls, "DELETE /api/v2/fuel/payments/fees/4")).toHaveLength(0);
    const confirm = within(await screen.findByRole("dialog"));
    expect(confirm.getByText("Delete this $32.00 fee?")).toBeInTheDocument();
    await userEvent.click(confirm.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, "DELETE /api/v2/fuel/payments/fees/4")).toHaveLength(1));
  });

  it("keeps Add payment shut when nothing is open", async () => {
    mockFetch(routes({ "GET /api/v2/fuel/payments/open": { body: {
      invoices: [], cards: [], fees: [], invoices_cents: 0, cards_cents: 0, fees_cents: 0, due_cents: 0,
    } } }));
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    await waitFor(() => expect(screen.getByRole("button", { name: "+ Add payment" })).toBeDisabled());
    // The empty lists say what to do: a fee can be added, a payment cannot yet.
    await waitFor(() => expect(screen.getAllByRole("button", { name: "+ Add fee" })).toHaveLength(2));
    await userEvent.click(screen.getAllByRole("button", { name: "+ Add fee" })[1]);
    expect(await screen.findByRole("dialog", { name: "Add fee" })).toBeInTheDocument();
  });

  it("offers the first payment in its empty list", async () => {
    mockFetch(routes());
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    await waitFor(() => expect(screen.getAllByRole("button", { name: "+ Add payment" })).toHaveLength(2));
    await userEvent.click(screen.getAllByRole("button", { name: "+ Add payment" })[1]);
    expect(await screen.findByRole("dialog", { name: "Add payment" })).toBeInTheDocument();
  });

  it("asks for at least one tick", async () => {
    const calls = mockFetch(routes());
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    await userEvent.click(await addPayment());
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Add payment" }));
    expect(dialog.getByText("Tick at least one invoice, card row or fee.")).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/fuel/payments")).toHaveLength(0);
  });

  it("sets a card row's fee in cents", async () => {
    const calls = mockFetch(routes());
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    // The card row opens its fee (UI-STANDARDS §7: the row is the way in).
    await userEvent.click(await screen.findByText("Credit (3)"));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.type(dialog.getByRole("textbox"), "12");
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/fuel/payments/card-fee")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/fuel/payments/card-fee")[0].body).toEqual({
      day: "2026-11-11", code: "3", fee_cents: 1_200,
    });
  });

  // Each button follows its own box of Fuel: invoices and payments
  // (owner, 2026-12-28): Add records, Edit sets a card's fee and undoes.
  it.each([
    [["read"], { add: false, edit: false, remove: false }],
    [["read", "create"], { add: true, edit: false, remove: false }],
    [["read", "update"], { add: false, edit: true, remove: false }],
    [["read", "delete"], { add: false, edit: false, remove: true }],
  ])("shows the buttons of the boxes held: %j", async (actions, shown) => {
    signInAs({
      role: "employee",
      permissions: ["day_close.read", "day_close.update", ...actions.map((a) => `fuel_invoices.${a}`)],
    });
    mockFetch(routes({ "GET /api/v2/fuel/payments": { body: { ...PAYMENTS, total: 1, rows: [{
      id: 1, pay_date: "2026-11-12", payee: "", ref_no: "", bank: "", amount_cents: 100,
      invoice_count: 1, card_count: 1, fee_count: 0,
    }] } } }));
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    await screen.findByText("Credit (3)");
    await screen.findByText("1 invoice, 1 card amount");
    const there = (name: string | RegExp) => screen.queryAllByRole("button", { name }).length > 0;
    expect(there("+ Add payment")).toBe(shown.add);
    expect(there("+ Add fee")).toBe(shown.add);
    expect(there(/Credit \(3\)/)).toBe(shown.edit); // the row opens its fee
    expect(there("Undo payment")).toBe(shown.edit);
    expect(there("Delete")).toBe(shown.remove);
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    mockFetch(routes());
    renderRoute(<FuelPayments />, { path: "/fuel/payments" });
    await screen.findByText("Credit (3)");
    await userEvent.click(screen.getAllByRole("button", { name: "+ Agregar pago" })[0]);
    await screen.findByRole("dialog");
    expect(englishLeftovers(document.body, ["fuel."])).toEqual([]);
  });
});
