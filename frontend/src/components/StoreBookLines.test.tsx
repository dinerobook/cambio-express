import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { storeBookLabel } from "../api/storebook";
import StoreBookLines from "./StoreBookLines";
import { ToastProvider } from "./ui";
import { setLanguage } from "../i18n";
import { callsTo, mockFetch } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { signInAs } from "../test/renderRoute";

// Chart of accounts → Custom fields (owner, 2026-12-29): a card for In
// and one for Out, "Add field" over them (where it goes, a name and one
// question, never a code or a category), "Edit fields" on each: its own
// fields are renamed or deleted, a built-in one has a switch (owner,
// 2026-12-30). A deleted one that has money on old days is `hidden`.

const URL = "/api/v2/storebook/lines";

function line(over: Record<string, unknown>) {
  return {
    key: "", name: "", section: "store_lines", column: "tenders", custom: true,
    hidden: false, in_use: false, always_on: false, in_total: true,
    type_key: null, type_payout: false, code: "X", category: "tender",
    source: "entry", formula: null, carry_from: null, used_by: null,
    departments: [], payment_types: [], register_fills: false, ...over,
  };
}
const builtIn = { custom: false, in_use: true };
const BUILT_IN = [
  line({ ...builtIn, key: "taxable_sales", name: "Taxable", section: "sales",
    column: "sales", category: "revenue", register_fills: true }),
  line({ ...builtIn, key: "cards", name: "Cards", section: "cards", register_fills: true }),
  line({ ...builtIn, key: "safe_drop", name: "Safe drop", section: "paid_out", hidden: true }),
  line({ ...builtIn, key: "closing_cash", name: "Closing cash", section: "closing_cash", always_on: true }),
];
const LINES = [
  ...BUILT_IN,
  line({ key: "line:5", name: "Ice bags", column: "sales", category: "revenue" }),
  line({ key: "line:6", name: "Scratch", column: "sales", category: "liability",
    type_key: "lottery_sell", departments: ["Scratch"], in_use: true }),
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

function open(over: Record<string, unknown> = {}) {
  const calls = mockFetch({
    [`GET ${URL}`]: { body: ALL }, [`POST ${URL}`]: { body: ALL },
    [`PATCH ${URL}/*`]: { body: ALL }, [`DELETE ${URL}/*`]: { body: ALL }, ...over,
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider><StoreBookLines /></ToastProvider>
    </QueryClientProvider>,
  );
  return calls;
}
const card = async (name: "In" | "Out") =>
  within(await screen.findByRole("group", { name }));
async function press(name: string) {
  await userEvent.click(await screen.findByRole("button", { name }));
  return within(await screen.findByRole("dialog"));
}
async function add(side: RegExp) {
  const dialog = await press("+ Add field");
  await userEvent.click(dialog.getByRole("button", { name: side }));
  return dialog;
}
const IN = /^In Money that comes in/;
const OUT = /^Out Money that goes out/;

beforeEach(() => signInAs({ also: ["custom_fields.update"] }));
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

describe("two of one name", () => {
  // The store's own is called as this person reads the built-in one;
  // the server compares the English name alone.
  it("are not on together", async () => {
    setLanguage("es");
    const name = storeBookLabel("house_account", "House account");
    expect(name).not.toBe("House account");
    const calls = open({ [`GET ${URL}`]: { body: { ready: [], lines: [
      line({ key: "house_account", name: "House account", custom: false, hidden: true }),
      line({ key: "line:9", name }),
    ] } } });
    const out = within(await screen.findByRole("group", { name: "Salidas" }));
    await userEvent.click(out.getByRole("button", { name: /Editar/ }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("switch"));
    const said = await dialog.findByRole("alert");
    expect(said).toHaveTextContent(`Su tienda agregó un campo llamado ${name}. Elimínelo`);
    // Brought into sight: the list may be scrolled down.
    await waitFor(() => expect(said.parentElement).toHaveFocus());
    expect(calls.filter((c) => c.method === "PATCH")).toHaveLength(0);
  });
});

describe("the two cards", () => {
  it("each lists its own fields and says what the Retail P&L does with them", async () => {
    open();
    const inCard = await card("In");
    const ice = within(inCard.getByText("Ice bags").closest("li")!);
    expect(ice.getByText("Sales on the Retail P&L")).toBeInTheDocument();
    // A lottery field: only its commission counts, so no claim is made.
    const scratch = within(inCard.getByText("Scratch").closest("li")!);
    expect(scratch.getByText("The register fills it")).toBeInTheDocument();
    expect(inCard.queryByText(/Not on the Retail P&L/)).toBeNull();
    expect(inCard.getByText("Already there: Taxable")).toBeInTheDocument();
    expect(inCard.queryByText("Rent paid")).toBeNull();

    const outCard = await card("Out");
    expect(within(outCard.getByText("Rent paid").closest("li")!)
      .getByText("Expense on the Retail P&L")).toBeInTheDocument();
    // Built-in ones that are on; a deleted one is nowhere.
    expect(outCard.getByText("Already there: Cards, Closing cash")).toBeInTheDocument();
    expect(screen.queryByText(/Old deposit/)).toBeNull();
  });

  it("a card whose only field was deleted has none", async () => {
    open({ [`GET ${URL}`]: { body: { ready: [], lines: [
      line({ key: "line:7", name: "Rent paid", hidden: true, in_use: true })] } } });
    expect((await card("Out")).getByText("No fields yet")).toBeInTheDocument();
  });

  it("a typed field that is not counted says so", async () => {
    open({ [`GET ${URL}`]: { body: {
      ready: [], lines: [line({ key: "line:1", name: "Bank deposit", category: "asset" }),
        line({ key: "line:2", name: "Rewards", category: "revenue" }),
        line({ key: "line:3", name: "Milk bought", category: "cogs" })],
    } } });
    const outCard = await card("Out");
    expect(within(outCard.getByText("Bank deposit").closest("li")!)
      .getByText("Not on the Retail P&L")).toBeInTheDocument();
    expect(within(outCard.getByText("Milk bought").closest("li")!)
      .getByText("Cost of goods on the Retail P&L")).toBeInTheDocument();
    // Taken off sales: neither sentence would be true.
    expect(within(outCard.getByText("Rewards").closest("li")!)
      .queryByText(/Retail P&L/)).toBeNull();
  });

  it("a new store is told the next step", async () => {
    open({ [`GET ${URL}`]: { body: { lines: BUILT_IN, ready: READY } } });
    for (const name of ["In", "Out"] as const) {
      const side = await card(name);
      expect(side.getByText("No fields yet")).toBeInTheDocument();
      expect(side.getByText("Press Add field to make the first one.")).toBeInTheDocument();
    }
  });

  it("says when the fields could not be read, with a way to try again", async () => {
    const calls = open({ [`GET ${URL}`]: { status: 500, body: {} } });
    await userEvent.click(await screen.findByRole("button", { name: /Try again|Retry/ }));
    await waitFor(() => expect(callsTo(calls, `GET ${URL}`).length).toBeGreaterThan(1));
    expect(screen.queryByRole("button", { name: "+ Add field" })).toBeNull();
  });
});

describe("Add field", () => {
  it("asks where it goes and its name before anything is sent", async () => {
    const calls = open();
    const dialog = await press("+ Add field");
    // Nothing is chosen for the person, and the P&L question waits.
    for (const side of [IN, OUT]) {
      expect(dialog.getByRole("button", { name: side })).toHaveAttribute("aria-pressed", "false");
    }
    expect(dialog.queryByRole("checkbox")).toBeNull();
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    // The person is taken to the first thing that is missing.
    expect(dialog.getByRole("group", { name: "Where does it go?" }))
      .toHaveAccessibleDescription("Choose In or Out.");
    expect(dialog.getByRole("button", { name: IN })).toHaveFocus();
    expect(dialog.getByText("Type a name.")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: IN }));
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    expect(dialog.getByLabelText(/^Name/)).toHaveFocus();
    expect(callsTo(calls, `POST ${URL}`)).toHaveLength(0);
  });

  it("adds it to In as sales", async () => {
    const calls = open();
    const dialog = await add(IN);
    await userEvent.type(dialog.getByLabelText(/^Name/), "Propane");
    expect(dialog.getByRole("checkbox", { name: "Count it as sales on the Retail P&L" })).toBeChecked();
    // Out's ready-made ones are not offered on In.
    expect(dialog.queryByRole("button", { name: "Bank deposit" })).toBeNull();
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)).toHaveLength(1));
    expect(callsTo(calls, `POST ${URL}`)[0].body).toEqual({
      name: "Propane", column: "sales", category: "revenue", in_total: true, source: "entry",
    });
    expect(await screen.findByText("Propane added to the Daily book.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("a ready-made one fills the form and keeps its own kind of money", async () => {
    const calls = open();
    const dialog = await add(IN);
    await userEvent.click(dialog.getByRole("button", { name: "Owner put in" }));
    // The owner's own money is no sale.
    expect(dialog.getByRole("checkbox")).not.toBeChecked();
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)[0].body)
      .toMatchObject({ name: "Owner put in", category: "equity" }));
  });

  it("a ready-made name typed by hand is the same as pressed", async () => {
    const calls = open();
    const dialog = await press("+ Add field");
    await userEvent.type(dialog.getByLabelText(/^Name/), "owner put in");
    await userEvent.click(dialog.getByRole("button", { name: IN }));
    expect(dialog.getByRole("checkbox")).not.toBeChecked();
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)[0].body)
      .toMatchObject({ category: "equity" }));
  });

  it("on In it is no sale once the person takes the tick off", async () => {
    const calls = open();
    const dialog = await add(IN);
    await userEvent.type(dialog.getByLabelText(/^Name/), "Money held for others");
    const box = dialog.getByRole("checkbox", { name: "Count it as sales on the Retail P&L" });
    expect(box).toBeChecked();
    await userEvent.click(box);
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)[0].body)
      .toMatchObject({ column: "sales", category: "liability" }));
  });

  it("on Out it is an expense only when the person says so", async () => {
    const calls = open();
    const dialog = await add(OUT);
    await userEvent.click(dialog.getByRole("button", { name: "Bank deposit" }));
    expect(dialog.getByText("Cash taken to the bank.")).toBeInTheDocument();
    const box = dialog.getByRole("checkbox", { name: "Count it as an expense on the Retail P&L" });
    expect(box).not.toBeChecked();
    await userEvent.click(box);
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)[0].body)
      .toMatchObject({ column: "tenders", category: "expense" }));
  });

  it("a change of mind to the other card asks its own question again", async () => {
    const calls = open();
    const dialog = await add(IN);
    await userEvent.type(dialog.getByLabelText(/^Name/), "Ice machine repair");
    await userEvent.click(dialog.getByRole("button", { name: OUT }));
    expect(dialog.getByLabelText(/^Name/)).toHaveValue("Ice machine repair");
    expect(dialog.getByRole("checkbox", { name: "Count it as an expense on the Retail P&L" }))
      .not.toBeChecked();
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)[0].body)
      .toMatchObject({ column: "tenders", category: "tender" }));
  });

  it("says why a name was refused, and keeps it", async () => {
    open({ [`POST ${URL}`]: {
      status: 422, body: { detail: "There is already a field named 'Ice bags'." } } });
    const dialog = await add(OUT);
    await userEvent.type(dialog.getByLabelText(/^Name/), "Ice bags");
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("Ice bags");
    expect(dialog.getByLabelText(/^Name/)).toHaveValue("Ice bags");
  });

  it("a built-in name is refused as the person reads it", async () => {
    setLanguage("es");
    const calls = open();
    const dialog = await press("+ Agregar campo");
    await userEvent.click(dialog.getByRole("button", { name: /^Salida/ }));
    const name = dialog.getByLabelText(/^Nombre/);
    const cards = storeBookLabel("cards", "Cards");
    expect(cards).not.toBe("Cards");
    await userEvent.type(name, ` ${cards.toUpperCase()} `);
    expect(name).not.toHaveAttribute("aria-invalid");
    await userEvent.click(dialog.getByRole("button", { name: "Agregar campo" }));
    expect(name).toHaveAccessibleDescription(`Ya hay un campo llamado ${cards}.`);
    expect(name).toHaveFocus();
    expect(callsTo(calls, `POST ${URL}`)).toHaveLength(0);
    // Off, or on the other side, it is free.
    await userEvent.click(dialog.getByRole("button", { name: /^Entrada/ }));
    await userEvent.click(dialog.getByRole("button", { name: "Agregar campo" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)).toHaveLength(1));
  });

  it("a deleted field comes back instead of a second one", async () => {
    const calls = open({ [`GET ${URL}`]: { body: {
      ...ALL, lines: LINES.map((l) => (l.key === "line:7" ? { ...l, hidden: true } : l)),
    } } });
    const dialog = await add(OUT);
    await userEvent.type(dialog.getByLabelText(/^Name/), "rent  PAID");
    expect(dialog.getByText(/had this field before\. It comes back/)).toBeInTheDocument();
    // On the other card it would be a field of its own.
    await userEvent.click(dialog.getByRole("button", { name: IN }));
    expect(dialog.queryByText(/It comes back/)).toBeNull();
    await userEvent.click(dialog.getByRole("button", { name: OUT }));
    // It was an expense: the box starts so, and its old months stay.
    expect(dialog.getByRole("checkbox")).toBeChecked();
    expect(dialog.queryByText("This changes the months before too.")).toBeNull();
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(callsTo(calls, `PATCH ${URL}/line%3A7`)).toHaveLength(1));
    expect(callsTo(calls, `PATCH ${URL}/line%3A7`)[0].body).toEqual({ hidden: false });
    expect(callsTo(calls, `POST ${URL}`)).toHaveLength(0);
    expect(await screen.findByText("Rent paid added to the Daily book.")).toBeInTheDocument();
  });

  it("one that comes back says it when its tick is changed", async () => {
    const calls = open({ [`GET ${URL}`]: { body: {
      ...ALL, lines: LINES.map((l) => (l.key === "line:7" ? { ...l, hidden: true } : l)),
    } } });
    const dialog = await add(OUT);
    await userEvent.type(dialog.getByLabelText(/^Name/), "Rent paid");
    await userEvent.click(dialog.getByRole("checkbox"));
    expect(dialog.getByText("This changes the months before too.")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(callsTo(calls, `PATCH ${URL}/line%3A7`)[0].body)
      .toEqual({ hidden: false, category: "tender" }));
  });

  it("one made for a department type comes back as it was, and nothing is asked", async () => {
    const calls = open({ [`GET ${URL}`]: { body: {
      ...ALL, lines: LINES.map((l) => (l.key === "line:6" ? { ...l, hidden: true } : l)),
    } } });
    const dialog = await add(IN);
    await userEvent.type(dialog.getByLabelText(/^Name/), "Scratch");
    expect(dialog.queryByRole("checkbox")).toBeNull();
    await userEvent.click(dialog.getByRole("button", { name: "Add field" }));
    await waitFor(() => expect(callsTo(calls, `PATCH ${URL}/line%3A6`)[0].body)
      .toEqual({ hidden: false }));
  });

  it("a double click adds one", async () => {
    let answer: (v: unknown) => void = () => {};
    const calls = open({ [`POST ${URL}`]: () => new Promise((r) => { answer = r; }) });
    const dialog = await add(IN);
    await userEvent.type(dialog.getByLabelText(/^Name/), "Propane");
    await userEvent.dblClick(dialog.getByRole("button", { name: "Add field" }));
    expect(callsTo(calls, `POST ${URL}`)).toHaveLength(1);
    answer({ body: ALL });
  });
});

describe("Edit fields", () => {
  it("lists the card's fields, its own first, and switches one on at once", async () => {
    const calls = open();
    const dialog = await press("Edit fields: Out");
    expect(dialog.getAllByRole("listitem").map((li) => li.querySelector("span span")?.textContent))
      .toEqual(["Rent paid", "Lotto PO", "Cards", "Safe drop", "Closing cash"]);
    expect(dialog.queryByText("Taxable")).toBeNull();
    expect(dialog.getByText("Always on")).toBeInTheDocument();
    expect(dialog.queryByRole("switch", { name: "Closing cash on the Daily book" })).toBeNull();
    expect(dialog.getByText(/only if you count the drawer alone/)).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("switch", { name: "Safe drop on the Daily book" }));
    await waitFor(() => expect(callsTo(calls, `PATCH ${URL}/safe_drop`)[0].body)
      .toEqual({ hidden: false }));
  });

  it("only the built-in ones have a switch", async () => {
    open();
    const dialog = await press("Edit fields: Out");
    expect(dialog.getAllByRole("switch").map((s) => s.getAttribute("aria-label")))
      .toEqual(["Cards on the Daily book", "Safe drop on the Daily book"]);
  });

  it("asks before a built-in field the register fills goes off, naming its departments", async () => {
    const calls = open({ [`GET ${URL}`]: { body: { ...ALL, lines: LINES.map((l) => (
      l.key === "cards" ? { ...l, departments: ["Card fees", "Gift cards"] } : l)) } } });
    const dialog = await press("Edit fields: Out");
    await userEvent.click(dialog.getByRole("switch", { name: "Cards on the Daily book" }));
    expect(await screen.findByText(/Card fees, Gift cards/)).toBeInTheDocument();
    expect(callsTo(calls, `PATCH ${URL}/cards`)).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Switch off" }));
    await waitFor(() => expect(callsTo(calls, `PATCH ${URL}/cards`)[0].body)
      .toEqual({ hidden: true }));
  });

  it("renames a field, and says a changed tick reaches the months before", async () => {
    const calls = open();
    const dialog = await press("Edit fields: Out");
    await userEvent.click(dialog.getAllByRole("button", { name: "Edit" })[0]);
    const name = await screen.findByLabelText(/^Name/);
    expect(name).toHaveValue("Rent paid");
    // Where it goes is not asked again.
    expect(screen.queryByText("Where does it go?")).toBeNull();
    const box = screen.getByRole("checkbox");
    expect(box).toBeChecked();
    expect(screen.queryByText("This changes the months before too.")).toBeNull();
    await userEvent.click(box);
    expect(screen.getByText("This changes the months before too.")).toBeInTheDocument();
    await userEvent.click(box);
    await userEvent.clear(name);
    await userEvent.type(name, "Rent");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, `PATCH ${URL}/line%3A7`)[0].body)
      .toEqual({ name: "Rent" }));
    // Back to the list, not out of the popup.
    expect(await screen.findByText("Switch off a field your store does not use.")).toBeInTheDocument();
  });

  it("deletes only with the Delete box", async () => {
    const calls = open();
    const first = await press("Edit fields: Out");
    expect(first.queryByRole("button", { name: "Delete" })).toBeNull();
    await userEvent.click(first.getByRole("button", { name: "Close" }));

    signInAs({ also: ["custom_fields.update", "custom_fields.delete"] });
    const dialog = await press("Edit fields: Out");
    // Every field of its own, whatever is on it.
    expect(dialog.getAllByRole("button", { name: "Delete" })).toHaveLength(2);
    await userEvent.click(dialog.getAllByRole("button", { name: "Delete" })[0]);
    const asks = within(await screen.findByRole("dialog", { name: "Delete Rent paid?" }));
    expect(asks.getByText("No day has a figure on it, so nothing is lost.")).toBeInTheDocument();
    await userEvent.click(asks.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, `DELETE ${URL}/line%3A7`)).toHaveLength(1));
    expect(await screen.findByText("Rent paid deleted.")).toBeInTheDocument();
  });

  it("says the past days keep it when a field with money is deleted", async () => {
    signInAs({ also: ["custom_fields.update", "custom_fields.delete"] });
    open({ [`GET ${URL}`]: { body: { ...ALL, lines: LINES.map((l) => (
      l.key === "line:7" ? { ...l, in_use: true } : l)) } } });
    const dialog = await press("Edit fields: Out");
    await userEvent.click(dialog.getAllByRole("button", { name: "Delete" })[0]);
    const asks = within(await screen.findByRole("dialog", { name: "Delete Rent paid?" }));
    expect(asks.getByText(/What was typed on it stays on its days and on the Retail P&L/))
      .toBeInTheDocument();
  });

  describe.each([
    ["departments", {}, "Departments on 'Lotto PO': Lotto PO, Scratch PO. Put them somewhere else first: Chart of accounts, Departments."],
    ["payment types", { departments: [], payment_types: ["Gift card"] }, "Payment types on 'Lotto PO': Gift card. Put them"],
    ["a formula", { departments: [], used_by: "Half" }, "'Half' uses 'Lotto PO' in its formula"],
  ])("with %s on it", (_what, over, said) => it("a field the register fills says what is on it and is not deleted", async () => {
    signInAs({ also: ["custom_fields.update", "custom_fields.delete"] });
    const calls = open({ [`GET ${URL}`]: { body: { ...ALL, lines: LINES.map((l) => (
      l.key === "line:8" ? { ...l, ...over } : l)) } } });
    const dialog = await press("Edit fields: Out");
    await userEvent.click(dialog.getAllByRole("button", { name: "Delete" })[1]);
    expect(await dialog.findByRole("alert")).toHaveTextContent(said);
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(0);
  }));

  it.each([
    ["Departments on 'Rent paid': Bait, Air. Put them somewhere else first: Chart of accounts, Departments.",
      "Departamentos en Rent paid: Bait, Air. Primero póngalos en otro lugar"],
    ["The register still fills 'Rent paid' from a department deleted long ago: Bait. Set up its number first: Departments.",
      "La caja todavía llena Rent paid desde un departamento eliminado hace tiempo: Bait."],
    ["The register fills 'Rent paid' from: Bait, Gift card. Its day close is not on for this store's Daily book, so they cannot be moved. Ask DineroBook support to switch it on first.",
      "La caja llena Rent paid desde: Bait, Gift card. Su cierre del día no está activado en el libro diario de esta tienda"],
  ])("the server's no to a delete is said in Spanish too: %s", async (detail, said) => {
    setLanguage("es");
    signInAs({ also: ["custom_fields.update", "custom_fields.delete"] });
    open({ [`DELETE ${URL}/*`]: { status: 409, body: { detail } } });
    const dialog = await press("Editar campos: Salidas");
    await userEvent.click(dialog.getAllByRole("button", { name: "Eliminar" })[0]);
    const asks = within(await screen.findByRole("dialog", { name: "¿Eliminar Rent paid?" }));
    await userEvent.click(asks.getByRole("button", { name: "Eliminar" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent(said);
  });
});

it("the Custom fields tab and its popups read in Spanish", async () => {
  setLanguage("es");
  signInAs({ also: ["custom_fields.update", "custom_fields.delete"] });
  open();
  expect(await screen.findByText("Dinero que entra")).toBeInTheDocument();
  expect(englishLeftovers(document.body, ["sbLines."])).toEqual([]);
  const form = await press("+ Agregar campo");
  await userEvent.click(form.getByRole("button", { name: /^Salidas/ }));
  expect(form.getByText("Básico")).toBeInTheDocument();
  expect(englishLeftovers(screen.getByRole("dialog"), ["sbLines."])).toEqual([]);
  await userEvent.click(form.getByRole("button", { name: "Cancelar" }));
  const list = await press("Editar campos: Salidas");
  expect(list.getByText("Siempre activo")).toBeInTheDocument();
  expect(englishLeftovers(screen.getByRole("dialog"), ["sbLines."])).toEqual([]);
});
