import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminDepartmentTypes from "./SuperadminDepartmentTypes";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute } from "../test/renderRoute";
import { SEED_BOOK_LINES, SEED_GROUPS, SEED_TYPES } from "../test/departmentTypes";
import { setCurrentIdentity } from "../lib/auth";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// System → Department types (owner, 2026-12-10): the superadmin's one
// list of retail department types and their rules.

const SA = {
  user_id: 1, username: "superadmin", full_name: "Owner", role: "superadmin",
  store_id: null,
  permissions: [
    "sa_department_types.read", "sa_department_types.create",
    "sa_department_types.update", "sa_department_types.delete",
  ],
};

const TYPES = SEED_TYPES.map((x) => (
  x.key === "merchandise" ? { ...x, department_count: 5, active_department_count: 3 } : x
));

// An empty group the superadmin added (it can be deleted).
const GROUPS = [
  ...SEED_GROUPS,
  { id: 7, key: "car_care", name: "Car care", example: "", sort_order: 70, type_count: 0 },
];

/** An answer's heading row (its name, example and actions). */
function groupHead(name: string) {
  return screen.getByRole("heading", { level: 3, name }).parentElement!.parentElement!;
}

beforeEach(() => {
  setCurrentIdentity(SA as never);
});
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

function routes() {
  return {
    "GET /api/v2/superadmin/department-types": {
      body: { types: TYPES, groups: GROUPS, book_lines: SEED_BOOK_LINES },
    },
    "POST /api/v2/superadmin/department-types": { status: 201, body: { type: TYPES[0] } },
    "PUT /api/v2/superadmin/department-types/*": { body: { type: TYPES[0] } },
  };
}

describe("SuperadminDepartmentTypes", () => {
  it("lists the types by group with their rules and how many use them", async () => {
    mockFetch(routes());
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Department types");
    const merch = (await screen.findByText("Merchandise", { selector: "td" })).closest("tr")!;
    expect(within(merch).getByText("Full sale")).toBeInTheDocument();
    expect(within(merch).getByText("3")).toBeInTheDocument();
    // The list shows the departments stores still use (3); Delete counts
    // deleted ones too (5), the number the server refuses on.
    expect(within(merch).getByRole("button", { name: "Delete (used by 5 departments)" }))
      .toBeDisabled();
    // The row opens Edit: no separate Edit button (UI-STANDARDS §7).
    expect(within(merch).queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    const lottery = screen.getByText("Lottery sales").closest("tr")!;
    expect(within(lottery).getByText("Commission only")).toBeInTheDocument();
    expect(within(lottery).getByText("No tax")).toBeInTheDocument();
  });

  it("adds a type with its rules", async () => {
    const calls = mockFetch(routes());
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await userEvent.click(await screen.findByRole("button", { name: "Add type" }));
    const dialog = await screen.findByRole("dialog", { name: "Add type" });
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Car wash");
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Answer/), "services");
    await userEvent.selectOptions(within(dialog).getByLabelText(/^How sales count/), "commission_only");
    await userEvent.type(within(dialog).getByLabelText(/^Commission/), "6");
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Daily book column/), "out");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "May be taxed" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/superadmin/department-types")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/superadmin/department-types")[0].body).toEqual({
      name: "Car wash", group_key: "services", revenue_mode: "commission_only",
      commission_rate: 0.06, allow_tax: false, default_track_inventory: false,
      allow_negative_sales: false, enable_margin: false, book_side: "out",
      book_line: "",
    });
  });

  it("puts a type on a built-in Daily book line", async () => {
    // Owner, 2026-12-15: the superadmin changes everything about a type,
    // including where the Daily book puts its sales.
    const calls = mockFetch(routes());
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await userEvent.click(await screen.findByRole("button", { name: "Add type" }));
    const dialog = await screen.findByRole("dialog", { name: "Add type" });
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Diesel");
    const line = within(dialog).getByRole("combobox", { name: "Daily book line" });
    expect(within(line).getByRole("option", { name: "Fuel sales" })).toBeInTheDocument();
    expect(within(line).getByRole("option", { name: "Taxable / Non tax (tax report)" })).toBeInTheDocument();
    await userEvent.selectOptions(line, "fuel_amount");
    // A type on a built-in line has no column of its own to pick.
    expect(within(dialog).queryByLabelText(/^Daily book column/)).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/superadmin/department-types")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/superadmin/department-types")[0].body).toMatchObject({
      name: "Diesel", book_line: "fuel_amount",
    });
  });

  it("adds an answer, with an example", async () => {
    const calls = mockFetch({
      ...routes(),
      "POST /api/v2/superadmin/department-type-groups": {
        status: 201, body: { group: GROUPS[6] },
      },
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await userEvent.click(await screen.findByRole("button", { name: "Add answer" }));
    const dialog = await screen.findByRole("dialog", { name: "Add answer" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(within(dialog).getByText("Give the answer a name.")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Car care");
    await userEvent.type(within(dialog).getByLabelText(/^Example/), "Air, vacuum");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/superadmin/department-type-groups")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/superadmin/department-type-groups")[0].body).toEqual({
      name: "Car care", example: "Air, vacuum",
    });
  });

  it("shows every answer, empty ones too, and offers them in the type's Answer box", async () => {
    mockFetch(routes());
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    expect(await screen.findByRole("heading", { level: 3, name: "Car care" })).toBeInTheDocument();
    expect(screen.getByText("No types under this answer.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add type" }));
    const dialog = await screen.findByRole("dialog", { name: "Add type" });
    const options = within(within(dialog).getByLabelText(/^Answer/)).getAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(
      ["Store sales", "Gas", "Lottery or Lotto sold", "Lottery or Lotto prizes paid",
        "Money for others", "Fees we keep", "Car care"],
    );
  });

  it("changes an answer's words, keeping its types", async () => {
    const calls = mockFetch({
      ...routes(),
      "PUT /api/v2/superadmin/department-type-groups/*": { body: { group: GROUPS[2] } },
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await screen.findByRole("heading", { level: 3, name: "Lottery or Lotto sold" });
    await userEvent.click(within(groupHead("Lottery or Lotto sold")).getByRole("button", { name: "Change its words" }));
    const dialog = await screen.findByRole("dialog", { name: "Change its words" });
    const name = within(dialog).getByLabelText(/^Name/);
    expect(name).toHaveValue("Lottery or Lotto sold");
    await userEvent.clear(name);
    await userEvent.type(name, "Lottery & lotto");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/superadmin/department-type-groups/3")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/superadmin/department-type-groups/3")[0].body).toEqual({
      name: "Lottery & lotto", example: "Scratch and Lotto tickets",
    });
  });

  it("moves a group up with every group's id in the new order", async () => {
    const calls = mockFetch({
      ...routes(),
      "PUT /api/v2/superadmin/department-type-groups": { body: { types: TYPES, groups: GROUPS } },
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await screen.findByRole("heading", { level: 3, name: "Lottery or Lotto sold" });
    await userEvent.click(within(groupHead("Lottery or Lotto sold")).getByRole("button", { name: "More actions" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Move up" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/superadmin/department-type-groups")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/superadmin/department-type-groups")[0].body).toEqual({ ids: [1, 3, 2, 4, 5, 6, 7] });
  });

  it("deletes only an empty group", async () => {
    const calls = mockFetch({
      ...routes(),
      "DELETE /api/v2/superadmin/department-type-groups/*": { body: { ok: true } },
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await screen.findByRole("heading", { level: 3, name: "Lottery or Lotto sold" });
    await userEvent.click(within(groupHead("Lottery or Lotto sold")).getByRole("button", { name: "More actions" }));
    expect(await screen.findByRole("menuitem", { name: "Delete" })).toHaveAttribute("aria-disabled", "true");
    await userEvent.keyboard("{Escape}");
    await userEvent.click(within(groupHead("Car care")).getByRole("button", { name: "More actions" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Delete" }));
    const confirm = await screen.findByRole("dialog", { name: "Delete the answer Car care?" });
    await userEvent.click(within(confirm).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, "DELETE /api/v2/superadmin/department-type-groups/7")).toHaveLength(1));
  });

  it("opens a type's Edit from its row, with each rule in plain words", async () => {
    mockFetch(routes());
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await userEvent.click(await screen.findByRole("button", { name: "Open Lottery sales" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit department type" });
    expect(within(dialog).getByLabelText(/^Name/)).toHaveValue("Lottery sales");
    expect(within(dialog).getByText(/no department of this type is ever taxed/)).toBeInTheDocument();
    expect(within(dialog).getByText(/starts with inventory tracking on/)).toBeInTheDocument();
  });

  it("asks first when a rule change reaches the stores' departments", async () => {
    const calls = mockFetch({
      ...routes(),
      "GET /api/v2/superadmin/department-types/*": { body: { departments: 5, stores: 2 } },
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await userEvent.click(await screen.findByRole("button", { name: "Open Merchandise" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit department type" });
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "May be taxed" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    const confirm = await screen.findByRole("dialog", { name: "Change departments in the stores?" });
    expect(within(confirm).getByText("Departments that change: 5")).toBeInTheDocument();
    expect(within(confirm).getByText("Stores they are in: 2")).toBeInTheDocument();
    const asked = calls.filter((c) => c.path.includes("/changes?"));
    expect(asked).toHaveLength(1);
    expect(asked[0].url.searchParams.get("allow_tax")).toBe("false");
    // Nothing saved until the confirm.
    expect(callsTo(calls, "PUT /api/v2/superadmin/department-types/1")).toHaveLength(0);
    await userEvent.click(within(confirm).getByRole("button", { name: "Save and change them" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/superadmin/department-types/1")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/superadmin/department-types/1")[0].body)
      .toMatchObject({ allow_tax: false });
  });

  it("saves a rule change that reaches nobody without asking", async () => {
    const calls = mockFetch({
      ...routes(),
      "GET /api/v2/superadmin/department-types/*": { body: { departments: 0, stores: 0 } },
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await userEvent.click(await screen.findByRole("button", { name: "Open Merchandise" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit department type" });
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "Has a retail margin" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/superadmin/department-types/1")).toHaveLength(1));
    expect(screen.queryByRole("dialog", { name: "Change departments in the stores?" })).toBeNull();
  });

  it("edits a type and a group by their stored names, never the translation", async () => {
    // A Spanish-reading superadmin saving "Mercancía" would rename the
    // type for every store (audit D1).
    setLanguage("es");
    const calls = mockFetch({
      ...routes(),
      "PUT /api/v2/superadmin/department-type-groups/*": { body: { group: GROUPS[2] } },
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await userEvent.click(await screen.findByRole("button", { name: "Abrir Mercancía" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText(/^Nombre/)).toHaveValue("Merchandise");
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/superadmin/department-types/1")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/superadmin/department-types/1")[0].body)
      .toMatchObject({ name: "Merchandise" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await userEvent.click(within(groupHead("Lotería o Lotto vendido")).getByRole("button", { name: "Cambiar sus palabras" }));
    const groupDialog = await screen.findByRole("dialog");
    expect(within(groupDialog).getByLabelText(/^Nombre/)).toHaveValue("Lottery or Lotto sold");
    expect(within(groupDialog).getByLabelText(/^Ejemplo/)).toHaveValue("Scratch and Lotto tickets");
  });

  it("moves one group at a time, from the order as it stands", async () => {
    let answer!: (r: Response) => void;
    const calls = mockFetch(routes());
    const fetchSpy = globalThis.fetch as unknown as ReturnType<typeof vi.fn>;
    const real = fetchSpy.getMockImplementation() as (
      input: RequestInfo | URL, init?: RequestInit,
    ) => Promise<Response>;
    fetchSpy.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === "PUT" && String(input).endsWith("/department-type-groups")) {
        calls.push({ method: "PUT", path: "/api/v2/superadmin/department-type-groups", url: new URL("http://x"), body: JSON.parse(String(init.body)) });
        return new Promise<Response>((r) => { answer = r; });
      }
      return real(input, init);
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await screen.findByRole("heading", { level: 3, name: "Lottery or Lotto sold" });
    await userEvent.click(within(groupHead("Lottery or Lotto sold")).getByRole("button", { name: "More actions" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Move up" }));
    // While the first move is on its way, Move is off.
    await userEvent.click(within(groupHead("Money for others")).getByRole("button", { name: "More actions" }));
    expect(await screen.findByRole("menuitem", { name: "Move up" })).toHaveAttribute("aria-disabled", "true");
    await userEvent.keyboard("{Escape}");
    expect(calls.filter((c) => c.method === "PUT")).toHaveLength(1);
    answer(new Response(JSON.stringify({ types: TYPES, groups: GROUPS, book_lines: SEED_BOOK_LINES }), {
      status: 200, headers: { "content-type": "application/json" },
    }));
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    mockFetch(routes());
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Tipos de departamento");
    await screen.findByText("Mercancía", { selector: "td" });
    expect(englishLeftovers(document.body, ["dtype.", "dept."])).toEqual([]);
  });
});
