import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import StoreBookLines from "./StoreBookLines";
import { ToastProvider } from "./ui";
import { setLanguage } from "../i18n";
import { setCurrentIdentity } from "../lib/auth";
import { callsTo, mockFetch } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";

// "Add line" and "Edit lines" at the foot of the Daily book's In and
// Out cards (owner, 2026-12-24): a name and one question, never a
// column, a code or a category.

const URL = "/api/v2/storebook/lines";

function line(over: Record<string, unknown>) {
  return {
    key: "", name: "", section: "store_lines", column: "tenders", custom: true,
    hidden: false, in_use: false, always_on: false, in_total: true,
    type_key: null, type_payout: false, code: "X", category: "tender",
    source: "entry", formula: null, carry_from: null, used_by: null,
    departments: [], register_fills: false, ...over,
  };
}
const builtIn = { custom: false, in_use: true };
const LINES = [
  line({ ...builtIn, key: "taxable_sales", name: "Taxable", section: "sales",
    column: "sales", category: "revenue", register_fills: true }),
  line({ ...builtIn, key: "cards", name: "Cards", section: "cards", register_fills: true }),
  line({ ...builtIn, key: "safe_drop", name: "Safe drop", section: "paid_out", hidden: true }),
  line({ ...builtIn, key: "closing_cash", name: "Closing cash", section: "closing_cash", always_on: true }),
  line({ key: "line:7", name: "Rent paid", category: "expense" }),
  line({ key: "line:8", name: "Lotto PO", in_use: true, departments: ["Lotto PO", "Scratch PO"] }),
  line({ key: "line:9", name: "Old deposit", column: "deposit", hidden: true }),
];
const READY = [
  { id: 1, level: "basic", name: "Bank deposit", column: "tenders",
    category: "asset", from_register: false, note: "Cash taken to the bank." },
  { id: 2, level: "basic", name: "Store expenses paid in cash", column: "tenders",
    category: "expense", from_register: false, note: "" },
  { id: 3, level: "advanced", name: "Owner put in", column: "sales",
    category: "equity", from_register: false, note: "" },
];
const ALL = { lines: LINES, ready: READY };

function open(side: "sales" | "tenders", over: Record<string, unknown> = {}) {
  const calls = mockFetch({
    [`GET ${URL}`]: { body: ALL }, [`POST ${URL}`]: { body: ALL },
    [`PATCH ${URL}/*`]: { body: ALL }, [`DELETE ${URL}/*`]: { body: ALL }, ...over,
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider><StoreBookLines side={side} /></ToastProvider>
    </QueryClientProvider>,
  );
  return calls;
}
async function press(name: string) {
  await userEvent.click(screen.getByRole("button", { name }));
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialog).queryByRole("status")).toBeNull());
  return within(dialog);
}

beforeEach(() => setCurrentIdentity(TEST_ADMIN as never));
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

describe("Add line", () => {
  it("asks a name and whether it is sales, on the card that was pressed", async () => {
    const calls = open("sales");
    const dialog = await press("+ Add line");
    await userEvent.type(await dialog.findByLabelText(/^Name/), "Propane");
    expect(dialog.getByRole("checkbox", { name: "Count it as sales on the Retail P&L" })).toBeChecked();
    // Out's ready-made ones are not offered on In.
    expect(dialog.queryByRole("button", { name: "Bank deposit" })).toBeNull();
    await userEvent.click(dialog.getByRole("button", { name: "Add line" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)).toHaveLength(1));
    expect(callsTo(calls, `POST ${URL}`)[0].body).toEqual({
      name: "Propane", column: "sales", category: "revenue", in_total: true, source: "entry",
    });
    expect(await screen.findByText("Propane added to the daily book.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("a ready-made one fills the form and keeps its own kind of money", async () => {
    const calls = open("sales");
    const dialog = await press("+ Add line");
    await userEvent.click(await dialog.findByRole("button", { name: "Owner put in" }));
    // The owner's own money is no sale.
    expect(dialog.getByRole("checkbox")).not.toBeChecked();
    await userEvent.click(dialog.getByRole("button", { name: "Add line" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)[0].body)
      .toMatchObject({ name: "Owner put in", category: "equity" }));
  });

  it("on Out it is an expense only when the person says so", async () => {
    const calls = open("tenders");
    const dialog = await press("+ Add line");
    await userEvent.click(await dialog.findByRole("button", { name: "Bank deposit" }));
    expect(dialog.getByText("Cash taken to the bank.")).toBeInTheDocument();
    const box = dialog.getByRole("checkbox", { name: "Count it as an expense on the Retail P&L" });
    expect(box).not.toBeChecked();
    await userEvent.click(box);
    await userEvent.click(dialog.getByRole("button", { name: "Add line" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)[0].body)
      .toMatchObject({ column: "tenders", category: "expense" }));
  });

  it("says why a name was refused, and keeps it", async () => {
    open("tenders", { [`POST ${URL}`]: {
      status: 422, body: { detail: "There is already a line named 'Cards'." } } });
    const dialog = await press("+ Add line");
    await userEvent.type(await dialog.findByLabelText(/^Name/), "Cards");
    await userEvent.click(dialog.getByRole("button", { name: "Add line" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("Cards");
    expect(dialog.getByLabelText(/^Name/)).toHaveValue("Cards");
  });

  it("a line switched off before comes back instead of a second one", async () => {
    const calls = open("tenders", { [`GET ${URL}`]: { body: {
      ...ALL, lines: LINES.map((l) => (l.key === "line:7" ? { ...l, hidden: true } : l)),
    } } });
    const dialog = await press("+ Add line");
    await userEvent.type(await dialog.findByLabelText(/^Name/), "rent  PAID");
    await userEvent.click(dialog.getByRole("button", { name: "Add line" }));
    await waitFor(() => expect(callsTo(calls, `PATCH ${URL}/line%3A7`)).toHaveLength(1));
    expect(callsTo(calls, `PATCH ${URL}/line%3A7`)[0].body).toEqual({ hidden: false });
    expect(callsTo(calls, `POST ${URL}`)).toHaveLength(0);
  });
});

describe("Edit lines", () => {
  it("lists the card's lines, and switches one on at once", async () => {
    const calls = open("tenders");
    const dialog = await press("Edit lines");
    expect(await dialog.findByText("Cards", { selector: "span" })).toBeInTheDocument();
    expect(dialog.queryByText("Taxable")).toBeNull();
    // An old line on no card of its own is still reachable.
    expect(dialog.getByText("Old deposit")).toBeInTheDocument();
    expect(dialog.getByText("Always on")).toBeInTheDocument();
    expect(dialog.queryByRole("switch", { name: "Closing cash on the daily book" })).toBeNull();
    expect(dialog.getByText(/only if you count the drawer alone/)).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("switch", { name: "Safe drop on the daily book" }));
    await waitFor(() => expect(callsTo(calls, `PATCH ${URL}/safe_drop`)[0].body)
      .toEqual({ hidden: false }));
  });

  it("asks before a line the register fills goes off, naming its departments", async () => {
    const calls = open("tenders");
    const dialog = await press("Edit lines");
    await userEvent.click(await dialog.findByRole("switch", { name: "Lotto PO on the daily book" }));
    expect(await screen.findByText(/Lotto PO, Scratch PO/)).toBeInTheDocument();
    expect(callsTo(calls, `PATCH ${URL}/line%3A8`)).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Switch off" }));
    await waitFor(() => expect(callsTo(calls, `PATCH ${URL}/line%3A8`)[0].body)
      .toEqual({ hidden: true }));
  });

  it("renames the store's own line and deletes only an unused one", async () => {
    signInAs({ also: ["chart_of_accounts.delete"] });
    const calls = open("tenders");
    const dialog = await press("Edit lines");
    // Two of its own are unused; Lotto PO holds departments.
    await waitFor(() => expect(dialog.getAllByRole("button", { name: "Delete" })).toHaveLength(2));
    await userEvent.click(dialog.getAllByRole("button", { name: "Edit" })[0]);
    const name = await screen.findByLabelText(/^Name/);
    expect(name).toHaveValue("Rent paid");
    expect(screen.getByRole("checkbox")).toBeChecked();
    await userEvent.clear(name);
    await userEvent.type(name, "Rent");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, `PATCH ${URL}/line%3A7`)[0].body)
      .toEqual({ name: "Rent" }));

    await userEvent.click((await screen.findAllByRole("button", { name: "Delete" }))[0]);
    expect(await screen.findByText("Delete Rent paid?")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Delete" }).at(-1)!);
    await waitFor(() => expect(callsTo(calls, `DELETE ${URL}/line%3A7`)).toHaveLength(1));
  });

  it("nobody without the right sees either button", () => {
    setCurrentIdentity({ ...TEST_ADMIN, role: "employee",
      permissions: ["day_close.read", "day_close.update"] } as never);
    open("sales");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    open("tenders");
    const add = await press("+ Agregar línea");
    expect(await add.findByText("Básico")).toBeInTheDocument();
    expect(englishLeftovers(screen.getByRole("dialog"), ["sbLines."])).toEqual([]);
    await userEvent.click(add.getByRole("button", { name: "Cancelar" }));
    const list = await press("Editar líneas");
    expect(await list.findByText("Siempre activa")).toBeInTheDocument();
    expect(englishLeftovers(screen.getByRole("dialog"), ["sbLines."])).toEqual([]);
  });
});
