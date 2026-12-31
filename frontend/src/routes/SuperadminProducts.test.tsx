import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminProducts from "./SuperadminProducts";
import { callsTo, mockFetch } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { renderRoute } from "../test/renderRoute";
import { setCurrentIdentity } from "../lib/auth";
import { setLanguage } from "../i18n";
import { pickFilter } from "../test/filters";

// System → Products (owner, 2026-12-25): the products every store
// shares. The superadmin corrects a name or a size, adds, deletes, and
// marks the ones that were looked at.

const URL = "/api/v2/superadmin/products";
const ROWS = [
  { id: 1, code: "049000006346", name: "Coke 20oz", size: "20 oz", is_verified: true },
  { id: 2, code: "028400090896", name: "chips", size: "", is_verified: false },
];

function signIn(...actions: string[]) {
  setCurrentIdentity({
    user_id: 1, username: "help", full_name: "Help", role: "staff",
    store_id: null, permissions: actions.map((a) => `sa_products.${a}`),
  } as never);
}

function open(rows = ROWS) {
  const calls = mockFetch({
    [`GET ${URL}`]: { body: { rows, total: rows.length, page: 1, total_pages: 1 } },
    [`POST ${URL}`]: { status: 201, body: { product: ROWS[0], items_changed: 0 } },
    [`PUT ${URL}/2`]: {
      body: { product: { ...ROWS[1], name: "Lay's Classic" }, items_changed: 3 },
    },
    [`DELETE ${URL}/2`]: { body: { ok: true } },
  });
  renderRoute(<SuperadminProducts />, { path: "/superadmin/products" });
  return calls;
}

beforeEach(() => signIn("read", "create", "update", "delete"));
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

describe("SuperadminProducts", () => {
  it("lists UPC, name, size and the checked mark, and nothing about stores", async () => {
    const calls = open();
    const coke = (await screen.findByText("Coke 20oz")).closest("tr")!;
    expect(within(coke).getByText("Checked")).toBeInTheDocument();
    expect(within(screen.getByText("chips").closest("tr")!).queryByText("Checked")).toBeNull();
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent?.trim()).filter(Boolean))
      .toHaveLength(4);
    await pickFilter("Checked", "Not checked");
    await waitFor(() => expect(
      callsTo(calls, `GET ${URL}`).at(-1)!.url.searchParams.get("checked"),
    ).toBe("0"));
  });

  it("corrects a name from the row; the UPC stays", async () => {
    const calls = open();
    await userEvent.click(await screen.findByRole("button", { name: "Edit chips" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("UPC 028400090896")).toBeInTheDocument();
    await userEvent.clear(dialog.getByLabelText(/^Name/));
    await userEvent.type(dialog.getByLabelText(/^Name/), "Lay's Classic");
    await userEvent.click(dialog.getByRole("checkbox"));
    await userEvent.click(dialog.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Lay's Classic saved.")).toBeInTheDocument();
    expect(callsTo(calls, `PUT ${URL}/2`)[0].body)
      .toEqual({ name: "Lay's Classic", size: "", is_verified: true });
  });

  it("adds a product; a scanner's Enter does not save it", async () => {
    const calls = open([]);
    expect(await screen.findByText("No products yet")).toBeInTheDocument();
    expect(screen.queryByRole("searchbox")).toBeNull();
    await userEvent.click(screen.getAllByRole("button", { name: "+ Add product" })[1]);
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.type(dialog.getByLabelText(/^UPC/), "049000006346{Enter}");
    expect(callsTo(calls, `POST ${URL}`)).toHaveLength(0);
    await userEvent.type(dialog.getByLabelText(/^Name/), "Coke 20oz");
    await userEvent.click(dialog.getByRole("button", { name: "Add product" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)[0].body)
      .toEqual({ code: "049000006346", name: "Coke 20oz", size: "", is_verified: true }));
  });

  it("deletes after asking", async () => {
    const calls = open();
    const row = within((await screen.findByText("chips")).closest("tr")!);
    await userEvent.click(row.getByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Delete chips?" }));
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, `DELETE ${URL}/2`)).toHaveLength(1));
  });

  it("a person who may only look gets no buttons", async () => {
    signIn("read");
    open();
    await screen.findByText("chips");
    expect(screen.queryByRole("button", { name: "+ Add product" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit chips" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    open();
    await screen.findByText("chips");
    expect(englishLeftovers(document.body, ["prod."])).toEqual([]);
  });
});
