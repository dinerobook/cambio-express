import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminStarterLines from "./SuperadminStarterLines";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute } from "../test/renderRoute";
import { SEED_BOOK_LINES, SEED_GROUPS, SEED_TYPES } from "../test/departmentTypes";
import { setCurrentIdentity } from "../lib/auth";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// System → Starting lines (owner, 2026-12-22): the ready-made Daily
// book lines the superadmin prepares, basic to advanced; a store takes
// what it needs on Chart of accounts → Lines.

const ALL = ["read", "create", "update", "delete"].map((a) => `sa_starter_lines.${a}`);
const SA = {
  user_id: 1, username: "superadmin", full_name: "Owner", role: "superadmin",
  store_id: null, permissions: [...ALL, "sa_department_types.read"],
};
const ROWS = [
  {
    id: 1, level: "basic", name: "Lottery sales", column: "sales",
    category: "liability", type_key: "lottery_sell", note: "Scratch tickets sold.",
  },
  {
    id: 2, level: "basic", name: "Bank deposit", column: "deposit",
    category: "asset", type_key: null, note: "Cash taken to the bank.",
  },
  {
    id: 3, level: "advanced", name: "Owner took out", column: "tenders",
    category: "equity", type_key: null, note: "",
  },
];
const URL = "/api/v2/superadmin/starter-lines";

function routes(over: Record<string, unknown> = {}) {
  return {
    [`GET ${URL}`]: { body: { rows: ROWS } },
    "GET /api/v2/superadmin/department-types": {
      body: { types: SEED_TYPES, groups: SEED_GROUPS, book_lines: SEED_BOOK_LINES },
    },
    [`POST ${URL}`]: { status: 201, body: { row: ROWS[0] } },
    [`PUT ${URL}/*`]: { body: { row: ROWS[1] } },
    [`DELETE ${URL}/*`]: { body: { ok: true } },
    ...over,
  };
}

function open() {
  renderRoute(<SuperadminStarterLines />, { path: "/superadmin/starter-lines" });
}

beforeEach(() => setCurrentIdentity(SA as never));
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

describe("SuperadminStarterLines", () => {
  it("lists the lines by level, an empty level saying so", async () => {
    mockFetch(routes());
    open();
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Starting lines");
    const lottery = within(
      (await screen.findByText("Scratch tickets sold.")).closest("tr") as HTMLElement,
    );
    // The line's name, and the type whose departments land on it.
    expect(await lottery.findAllByText("Lottery sales")).toHaveLength(2);
    expect(screen.getByRole("heading", { name: "Advanced" })).toBeInTheDocument();
    expect(screen.getByText("No lines at this level yet.")).toBeInTheDocument();
  });

  it("adds a line for a type without asking its column", async () => {
    const calls = mockFetch(routes());
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Add starting line" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.type(dialog.getByLabelText(/^Name/), "Money orders");
    await userEvent.selectOptions(dialog.getByLabelText("Level"), "more");
    expect(dialog.getByLabelText("Column")).toBeInTheDocument();
    const type = dialog.getByLabelText("For department type");
    // Merchandise and Fuel have a built-in place: no line to make.
    expect(within(type).queryByRole("option", { name: "Fuel" })).toBeNull();
    await userEvent.selectOptions(type, "money_order");
    expect(dialog.queryByLabelText("Column")).toBeNull();
    await userEvent.type(dialog.getByLabelText("Explanation"), "Sold here.");
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)).toHaveLength(1));
    expect(callsTo(calls, `POST ${URL}`)[0].body).toEqual({
      level: "more", name: "Money orders", column: "sales",
      type_key: "money_order", category: null, note: "Sold here.",
    });
  });

  it("keeps the kind of money unless the column moved, and deletes after asking", async () => {
    const calls = mockFetch(routes());
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Open Owner took out" }));
    let dialog = within(await screen.findByRole("dialog"));
    await userEvent.selectOptions(dialog.getByLabelText("Level"), "more");
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, `PUT ${URL}/3`)).toHaveLength(1));
    expect(callsTo(calls, `PUT ${URL}/3`)[0].body)
      .toMatchObject({ level: "more", column: "tenders", category: "equity" });

    await userEvent.click(await screen.findByRole("button", { name: "Open Bank deposit" }));
    dialog = within(await screen.findByRole("dialog"));
    await userEvent.selectOptions(dialog.getByLabelText("Column"), "tenders");
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, `PUT ${URL}/2`)).toHaveLength(1));
    expect(callsTo(calls, `PUT ${URL}/2`)[0].body)
      .toMatchObject({ column: "tenders", category: null });

    const row = within(screen.getByText("Cash taken to the bank.").closest("tr") as HTMLElement);
    await userEvent.click(row.getByRole("button", { name: "Delete" }));
    dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("Delete Bank deposit?")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, `DELETE ${URL}/2`)).toHaveLength(1));
  });

  it("a viewer opens, adds and deletes nothing", async () => {
    setCurrentIdentity({ ...SA, role: "staff", permissions: ["sa_starter_lines.read"] } as never);
    mockFetch(routes());
    open();
    expect(await screen.findByText("Bank deposit")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add starting line" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Open Bank deposit" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("says why a line was refused", async () => {
    mockFetch(routes({
      [`POST ${URL}`]: { status: 422, body: { detail: "The list already has a line with that name." } },
    }));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Add starting line" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.type(dialog.getByLabelText(/^Name/), "Bank deposit");
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByText("The list already has a line with that name."))
      .toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    mockFetch(routes());
    open();
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Líneas iniciales");
    await screen.findByText("Bank deposit");
    expect(englishLeftovers(document.body, ["starterLine.", "readyLines."])).toEqual([]);
  });
});
