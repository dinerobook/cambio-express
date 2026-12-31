import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { ExpenseCategories as Categories, StartingCategory } from "../api/expenses";
import { setLanguage } from "../i18n";
import { callsTo, mockFetch, type MockHandler } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { renderRoute, signInAs } from "../test/renderRoute";
import ExpenseCategories from "./ExpenseCategories";

// The Chart of accounts' Expense categories tab: Retail's own names.
// Each case is a row of api/Modules/RetailPL/SCENARIOS.md.

const BUILT_IN: Categories["built_in"] = [
  { slug: "goods", section: "expense" }, { slug: "fuel", section: "expense" },
  { slug: "bank_charges", section: "expense" }, { slug: "lottery", section: "income" },
];
const LIST: Categories = {
  rows: [
    { id: 1, slug: "rec_1", name: "Rent", section: "expense", used: 3 },
    { id: 2, slug: "rec_2", name: "Water", section: "expense", used: 0 },
    { id: 7, slug: "rec_7", name: "ATM commission", section: "income", used: 1 },
  ],
  built_in: BUILT_IN,
};
const START: StartingCategory[] = [
  { name: "Rent", section: "expense", have: true },
  { name: "Internet", section: "expense", have: false },
  { name: "Car wash", section: "income", have: false },
];
const routes = (
  list = LIST, start = START, over: Record<string, MockHandler> = {},
) => ({
  "GET /api/v2/expenses/categories": { body: list },
  "GET /api/v2/expenses/starting-categories": { body: { rows: start } },
  "POST /api/v2/expenses/categories": { status: 201, body: { ok: true } },
  "PUT /api/v2/expenses/categories/1": { body: { ok: true } },
  "DELETE /api/v2/expenses/categories/1": { body: { ok: true } },
  "POST /api/v2/expenses/starting-categories": { body: { added: 1 } },
  ...over,
});
const show = () => renderRoute(<ExpenseCategories />, { path: "/account/chart-of-accounts" });
const line = async (name: string) =>
  within((await screen.findByText(name)).closest("li") as HTMLElement);
const card = async (name: string) => within(await screen.findByRole("group", { name }));

beforeEach(() => signInAs());
afterEach(() => setLanguage("en"));

describe("the Expense categories tab", () => {
  it("lists the store's names in two cards, ours without buttons", async () => {
    mockFetch(routes());
    show();
    const expenses = await card("Expenses");
    expect(expenses.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      expect.stringContaining("RentUsed 3 times"),
      expect.stringContaining("WaterNot used yet"),
      "Goods bought for the storeAlways in the list",
      "Fuel boughtAlways in the list",
      "Bank chargesAlways in the list",
    ]);
    const income = await card("Other income");
    expect(income.getByText("ATM commission")).toBeInTheDocument();
    expect(income.getByText("Used 1 time")).toBeInTheDocument();
    expect(income.getByText("Lottery commission")).toBeInTheDocument();
    // Edit on the store's own two; nothing on ours.
    expect(expenses.getAllByRole("button")).toHaveLength(2);
    // Never an archive (owner, 2026-12-30).
    expect(document.body.textContent).not.toMatch(/archive|restore/i);
  });

  it("says what to do when there are none", async () => {
    mockFetch(routes({ rows: [], built_in: BUILT_IN }));
    show();
    expect((await card("Expenses")).getByText(/None of your own yet. For example Rent/))
      .toBeInTheDocument();
    expect((await card("Other income")).getByText(/For example ATM commission/))
      .toBeInTheDocument();
    expect(screen.getByText(/names you pick from when you add an expense/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Add category" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Add starting categories" }))
      .toBeInTheDocument();
  });

  it("adds a name once its side is said", async () => {
    const calls = mockFetch(routes());
    show();
    await userEvent.click(await screen.findByRole("button", { name: "+ Add category" }));
    const form = within(await screen.findByRole("dialog", { name: "Add category" }));
    const add = form.getByRole("button", { name: "Add category" });
    await userEvent.type(form.getByLabelText(/^Name/), " Internet ");
    await userEvent.click(add);
    expect(form.getByText("Pick Expenses or Other income.")).toBeInTheDocument();
    await userEvent.click(form.getByRole("button", { name: /^Expenses/ }));
    await userEvent.dblClick(add);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(callsTo(calls, "POST /api/v2/expenses/categories").map((c) => c.body))
      .toEqual([{ name: "Internet", section: "expense" }]);
  });

  it("renames one, and says why it was refused", async () => {
    const calls = mockFetch(routes(LIST, START, {
      "PUT /api/v2/expenses/categories/1": {
        status: 409, body: { detail: "“Water” is already in Expenses." },
      },
    }));
    show();
    await userEvent.click((await line("Rent")).getByRole("button", { name: "Edit" }));
    const form = within(await screen.findByRole("dialog", { name: "Edit category" }));
    expect(form.getByText("Everything already on it shows the new name.")).toBeInTheDocument();
    // It never moves to the other side.
    expect(form.queryByText("Where does it go?")).not.toBeInTheDocument();
    const name = form.getByLabelText(/^Name/);
    await userEvent.clear(name);
    await userEvent.type(name, "Water");
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByRole("alert")).toHaveTextContent("“Water” is already in Expenses.");
    expect(callsTo(calls, "PUT /api/v2/expenses/categories/1")[0].body).toEqual({ name: "Water" });
  });

  it("deletes with its own box only, and says what stays", async () => {
    mockFetch(routes());
    const { unmount } = show();
    expect((await line("Rent")).queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    unmount();
    signInAs({ also: ["expense_categories.delete"] });
    const calls = mockFetch(routes());
    show();
    await userEvent.click((await line("Rent")).getByRole("button", { name: "Delete" }));
    const ask = within(await screen.findByRole("dialog", { name: "Delete Rent?" }));
    expect(ask.getByText(/amounts already on it keep it/)).toBeInTheDocument();
    await userEvent.click(ask.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, "DELETE /api/v2/expenses/categories/1"))
      .toHaveLength(1));
  });

  it("adds only the ticked ones", async () => {
    const calls = mockFetch(routes());
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Add starting categories" }));
    const form = within(await screen.findByRole("dialog", { name: "Add starting categories" }));
    // Nothing is ticked for the store; what it has is closed.
    const rent = form.getByRole("checkbox", { name: /Rent/ });
    expect(rent).toBeChecked();
    expect(rent).toBeDisabled();
    expect(form.getByRole("checkbox", { name: "Internet" })).not.toBeChecked();
    expect(form.getByRole("button", { name: "Add categories" })).toBeDisabled();
    await userEvent.click(form.getByRole("checkbox", { name: "Internet" }));
    await userEvent.click(form.getByRole("checkbox", { name: "Car wash" }));
    expect(form.getByRole("button", { name: "Add 2 categories" })).toBeEnabled();
    await userEvent.click(form.getByRole("checkbox", { name: "Car wash" }));
    await userEvent.click(form.getByRole("button", { name: "Add 1 category" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(callsTo(calls, "POST /api/v2/expenses/starting-categories").map((c) => c.body))
      .toEqual([{ names: ["Internet"] }]);
  });

  it("shows no starting button when there is no list", async () => {
    const calls = mockFetch(routes(LIST, []));
    show();
    await card("Expenses");
    await waitFor(() => expect(callsTo(calls, "GET /api/v2/expenses/starting-categories"))
      .toHaveLength(1));
    expect(screen.queryByRole("button", { name: "Add starting categories" }))
      .not.toBeInTheDocument();
  });

  it("only lists for whoever may only delete", async () => {
    signInAs({ role: "employee", permissions: ["expense_categories.delete"] });
    const calls = mockFetch(routes());
    show();
    await card("Expenses");
    expect(screen.queryByRole("button", { name: /Add/ })).not.toBeInTheDocument();
    expect(callsTo(calls, "GET /api/v2/expenses/starting-categories")).toHaveLength(0);
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    mockFetch(routes());
    show();
    await screen.findByText("Rent");
    expect(englishLeftovers(document.body, ["expCat.", "exp.kind."])).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "+ Agregar categoría" }));
    await screen.findByRole("dialog");
    expect(englishLeftovers(document.body, ["expCat.", "exp.kind."])).toEqual([]);
  });
});
