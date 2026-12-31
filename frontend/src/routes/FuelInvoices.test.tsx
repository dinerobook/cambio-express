import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import FuelInvoices from "./FuelInvoices";
import { setLanguage } from "../i18n";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { englishLeftovers } from "../test/i18n";

// Fuel invoices (owner, 2026-12-15): per tank grade the net gallons and
// the line's amount (the total, no fee breakdown); cost per gallon is
// worked out; a blend has no tank and is not on the form.

const GRADES = {
  grades: [
    { id: 1, code: "001", name: "Regular", kind: "tank", blend: [], in_use: true },
    { id: 2, code: "002", name: "Plus", kind: "blend", in_use: false, blend: [] },
    { id: 3, code: "003", name: "Super", kind: "tank", blend: [], in_use: true },
  ],
  register_codes: [],
};
const INVOICE = {
  id: 7, invoice_date: "2026-11-11", payee: "Acme Fuel", invoice_no: "IN-100200", bol_no: "B-1",
  total_cents: 2_123_250, gallons: 7450, paid: false,
  lines: [{ grade_id: 1, grade_name: "Regular", net_gallons: 7450, amount_cents: 2_123_250, cost_per_gallon_cents: 285 }],
};
const PAID = { ...INVOICE, id: 8, invoice_no: "IN-1000", paid: true };
const LIST = { rows: [INVOICE, PAID], total: 2, page: 1, total_pages: 1 };

function routes(over: Record<string, unknown> = {}) {
  return {
    "GET /api/v2/fuel/grades": { body: GRADES },
    "GET /api/v2/fuel/invoices": { body: LIST },
    "POST /api/v2/fuel/invoices": { status: 201, body: { invoice: INVOICE } },
    "PUT /api/v2/fuel/invoices/7": { body: { invoice: INVOICE } },
    "DELETE /api/v2/fuel/invoices/7": { body: { ok: true } },
    ...over,
  };
}

afterEach(() => setLanguage("en"));

describe("Fuel invoices", () => {
  it("lists the invoices with gallons and total", async () => {
    mockFetch(routes());
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    const row = within((await screen.findByText("IN-100200")).closest("tr") as HTMLElement);
    expect(row.getByText("Acme Fuel")).toBeInTheDocument();
    expect(row.getByText("Regular 7,450")).toBeInTheDocument();
    expect(row.getByText("$21,232.50")).toBeInTheDocument();
  });

  it("adds an invoice: tank grades only, cost per gallon worked out, cents sent", async () => {
    const calls = mockFetch(routes());
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    await userEvent.click(await screen.findByRole("button", { name: "+ Add invoice" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.queryByLabelText("Net gallons of Plus")).not.toBeInTheDocument();
    await userEvent.type(dialog.getByLabelText("Payee"), "Acme Fuel");
    await userEvent.type(dialog.getByLabelText("Net gallons of Regular"), "7450");
    await userEvent.type(dialog.getByLabelText("Amount for Regular"), "21232.50");
    expect(dialog.getByText("$2.85 / gal")).toBeInTheDocument();
    expect(dialog.getByText("Invoice total: $21,232.50")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Add invoice" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/fuel/invoices")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/fuel/invoices")[0].body).toMatchObject({
      payee: "Acme Fuel",
      lines: [{ grade_id: 1, net_gallons: 7450, amount_cents: 2_123_250 }],
    });
  });

  it("asks for at least one grade's gallons", async () => {
    const calls = mockFetch(routes());
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    await userEvent.click(await screen.findByRole("button", { name: "+ Add invoice" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Add invoice" }));
    expect(dialog.getByText("Give the gallons of at least one grade.")).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/fuel/invoices")).toHaveLength(0);
  });

  it("deletes after asking", async () => {
    signInAs({ also: ["fuel_invoices.delete"] });
    const calls = mockFetch(routes());
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    const row = within((await screen.findByText("IN-100200")).closest("tr") as HTMLElement);
    await userEvent.click(row.getByRole("button", { name: "Delete" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, "DELETE /api/v2/fuel/invoices/7")).toHaveLength(1));
  });

  it("offers no Delete until the platform gives that box", async () => {
    mockFetch(routes());
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    await screen.findByText("IN-100200");
    expect(screen.getByRole("button", { name: "+ Add invoice" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  // Each button follows its own box of Fuel: invoices and payments
  // (owner, 2026-12-28).
  it.each([
    [["read"], { add: false, save: false, remove: false }],
    [["read", "create"], { add: true, save: false, remove: false }],
    [["read", "update"], { add: false, save: true, remove: false }],
    [["read", "delete"], { add: false, save: false, remove: true }],
  ])("shows the buttons of the boxes held: %j", async (actions, shown) => {
    signInAs({
      role: "employee",
      permissions: ["day_close.read", "day_close.update", ...actions.map((a) => `fuel_invoices.${a}`)],
    });
    mockFetch(routes());
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    await screen.findByText("IN-100200");
    expect(screen.queryAllByRole("button", { name: "+ Add invoice" })).toHaveLength(shown.add ? 1 : 0);
    expect(screen.queryAllByRole("button", { name: "Delete" })).toHaveLength(shown.remove ? 1 : 0);
    await userEvent.click(screen.getByText("IN-100200"));
    const opened = within(await screen.findByRole("dialog"));
    expect(opened.queryAllByRole("button", { name: "Save" })).toHaveLength(shown.save ? 1 : 0);
  });

  it("lets someone who may only add save a new one", async () => {
    signInAs({ role: "employee", permissions: ["fuel_invoices.read", "fuel_invoices.create"] });
    mockFetch(routes());
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    await userEvent.click(await screen.findByRole("button", { name: "+ Add invoice" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Add invoice" })).toBeEnabled();
    expect(dialog.getByLabelText("Net gallons of Regular")).toBeEnabled();
  });

  it("opens an unpaid invoice by its row; a paid one opens to read", async () => {
    const calls = mockFetch(routes());
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    const paid = within((await screen.findByText("IN-1000")).closest("tr") as HTMLElement);
    expect(paid.getByText("Paid")).toBeInTheDocument();
    expect(paid.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByText("IN-1000"));
    const reading = within(await screen.findByRole("dialog"));
    expect(reading.getByText(/^This invoice is paid/)).toBeInTheDocument();
    expect(reading.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
    await userEvent.click(reading.getAllByRole("button", { name: "Close" }).slice(-1)[0]);

    const unpaid = within(screen.getByText("IN-100200").closest("tr") as HTMLElement);
    expect(unpaid.getByText("Unpaid")).toBeInTheDocument();
    // No separate Edit: the row is the way in (UI-STANDARDS §7).
    expect(unpaid.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByText("IN-100200"));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByLabelText("Net gallons of Regular")).toHaveValue(7450);
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/fuel/invoices/7")).toHaveLength(1));
  });

  it("asks for the gallons of a grade that has only an amount", async () => {
    const calls = mockFetch(routes());
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    await userEvent.click(await screen.findByText("IN-100200"));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.clear(dialog.getByLabelText("Net gallons of Regular"));
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByText("Give the gallons for Regular, or clear its amount.")).toBeInTheDocument();
    expect(callsTo(calls, "PUT /api/v2/fuel/invoices/7")).toHaveLength(0);
  });

  it("says the grades failed to load instead of asking to set them up", async () => {
    mockFetch(routes({ "GET /api/v2/fuel/grades": { status: 500, body: { detail: "x" } } }));
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.queryByText("Set up your tank grades first")).not.toBeInTheDocument();
  });

  it("says to set up the tank grades first instead of a greyed-out Add", async () => {
    mockFetch(routes({ "GET /api/v2/fuel/grades": { body: { grades: [], register_codes: [] } } }));
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    expect(await screen.findByText("Set up your tank grades first")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set up grades" })).toHaveAttribute("href", "/fuel/grades");
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    mockFetch(routes());
    renderRoute(<FuelInvoices />, { path: "/fuel/invoices" });
    await screen.findByText("IN-100200");
    await userEvent.click(screen.getByRole("button", { name: "+ Agregar factura" }));
    await screen.findByRole("dialog");
    expect(englishLeftovers(document.body, ["fuel."])).toEqual([]);
  });
});
