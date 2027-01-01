import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminCategoryTemplates from "./SuperadminCategoryTemplates";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute } from "../test/renderRoute";
import { setCurrentIdentity } from "../lib/auth";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// System → Starting categories (owner, 2026-12-18): one list of P&L
// categories per kind of business, that a store can start with.

const ALL = ["read", "create", "update", "delete"].map((a) => `sa_category_templates.${a}`);
const SA = {
  user_id: 1, username: "superadmin", full_name: "Owner", role: "superadmin",
  store_id: null, permissions: ALL,
};
const ROWS = [
  { id: 1, business_type: "msb", section: "expense", name: "Rent", parent: "" },
  { id: 2, business_type: "cstore", section: "expense", name: "Utilities", parent: "" },
  { id: 3, business_type: "cstore", section: "expense", name: "Electricity", parent: "Utilities" },
  { id: 4, business_type: "cstore", section: "income", name: "Tobacco rebates", parent: "rebates_commissions" },
];
const URL = "/api/v2/superadmin/category-templates";

function routes() {
  return {
    [`GET ${URL}`]: { body: { rows: ROWS } },
    [`POST ${URL}`]: { status: 201, body: { row: ROWS[0] } },
    [`PUT ${URL}/*`]: { body: { row: ROWS[0] } },
    [`DELETE ${URL}/*`]: { body: { ok: true } },
  };
}

function open() {
  renderRoute(<SuperadminCategoryTemplates />, { path: "/superadmin/category-templates" });
}

beforeEach(() => setCurrentIdentity(SA as never));
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

describe("SuperadminCategoryTemplates", () => {
  it("shows one kind of business at a time, subs under their parent", async () => {
    mockFetch(routes());
    open();
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Starting categories");
    expect(await screen.findByText("Rent")).toBeInTheDocument();
    expect(screen.queryByText("Utilities")).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Convenience store" }));
    const names = [...document.querySelectorAll("tbody tr")].map((r) => r.querySelector("td")?.textContent);
    expect(names).toEqual(["Utilities", "Electricity", "Tobacco rebates"]);
    // Under a built-in line, by its name.
    expect(screen.getByText("Tobacco rebates").closest("tr")).toHaveTextContent("Rebates and bonuses");
  });

  it("adds one under another of the list, in that kind", async () => {
    const calls = mockFetch(routes());
    open();
    await userEvent.click(await screen.findByRole("tab", { name: "Convenience store" }));
    await userEvent.click(screen.getByRole("button", { name: "+ Add starting category" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Water");
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Under/), "Utilities");
    // Under something: no half to pick.
    expect(within(dialog).queryByLabelText(/^Section/)).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)).toHaveLength(1));
    expect(callsTo(calls, `POST ${URL}`)[0].body).toEqual({
      business_type: "cstore", section: "expense", name: "Water", parent: "Utilities",
    });
  });

  it("edits and deletes after a confirm", async () => {
    const calls = mockFetch(routes());
    open();
    const row = (await screen.findByText("Rent")).closest("tr")!;
    await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.clear(within(dialog).getByLabelText(/^Name/));
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Store rent");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, `PUT ${URL}/1`)).toHaveLength(1));
    await userEvent.click(within(row).getByRole("button", { name: "Delete" }));
    expect(callsTo(calls, `DELETE ${URL}/1`)).toHaveLength(0);
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, `DELETE ${URL}/1`)).toHaveLength(1));
  });

  it("view only: no Add, Edit or Delete", async () => {
    setCurrentIdentity({ ...SA, role: "staff", permissions: ["sa_category_templates.read"] } as never);
    mockFetch(routes());
    open();
    const row = (await screen.findByText("Rent")).closest("tr")!;
    expect(screen.queryByRole("button", { name: "+ Add starting category" })).toBeNull();
    expect(within(row).queryByRole("button")).toBeNull();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    mockFetch(routes());
    open();
    await screen.findByText("Rent");
    expect(englishLeftovers(document.body, ["starter.", "storeCat."])).toEqual([]);
  });
});
