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
  x.key === "merchandise" ? { ...x, department_count: 3 } : x
));

// An empty group the superadmin added (it can be deleted).
const GROUPS = [
  ...SEED_GROUPS,
  { id: 6, key: "car_care", name: "Car care", sort_order: 60, type_count: 0 },
];

/** A group's heading row (its name and its actions). */
function groupHead(name: string) {
  return screen.getByRole("heading", { level: 3, name }).parentElement!;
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
    // A type a department has cannot be deleted.
    expect(within(merch).getByRole("button", { name: "Delete" })).toBeDisabled();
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
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Group/), "services");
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

  it("adds a group", async () => {
    const calls = mockFetch({
      ...routes(),
      "POST /api/v2/superadmin/department-type-groups": {
        status: 201, body: { group: GROUPS[5] },
      },
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await userEvent.click(await screen.findByRole("button", { name: "Add group" }));
    const dialog = await screen.findByRole("dialog", { name: "Add group" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(within(dialog).getByText("Give the group a name.")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Car care");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/superadmin/department-type-groups")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/superadmin/department-type-groups")[0].body).toEqual({ name: "Car care" });
  });

  it("shows every group, empty ones too, and offers them in the type's Group box", async () => {
    mockFetch(routes());
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    expect(await screen.findByRole("heading", { level: 3, name: "Car care" })).toBeInTheDocument();
    expect(screen.getByText("No types in this group.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add type" }));
    const dialog = await screen.findByRole("dialog", { name: "Add type" });
    const options = within(within(dialog).getByLabelText(/^Group/)).getAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(
      ["Merchandise", "Fuel", "Lottery", "Services", "Misc", "Car care"],
    );
  });

  it("renames a group, keeping its types", async () => {
    const calls = mockFetch({
      ...routes(),
      "PUT /api/v2/superadmin/department-type-groups/*": { body: { group: GROUPS[2] } },
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await screen.findByRole("heading", { level: 3, name: "Lottery" });
    await userEvent.click(within(groupHead("Lottery")).getByRole("button", { name: "Rename group" }));
    const dialog = await screen.findByRole("dialog", { name: "Rename group" });
    const name = within(dialog).getByLabelText(/^Name/);
    expect(name).toHaveValue("Lottery");
    await userEvent.clear(name);
    await userEvent.type(name, "Lottery & lotto");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/superadmin/department-type-groups/3")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/superadmin/department-type-groups/3")[0].body).toEqual({ name: "Lottery & lotto" });
  });

  it("moves a group up with every group's id in the new order", async () => {
    const calls = mockFetch({
      ...routes(),
      "PUT /api/v2/superadmin/department-type-groups": { body: { types: TYPES, groups: GROUPS } },
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await screen.findByRole("heading", { level: 3, name: "Lottery" });
    await userEvent.click(within(groupHead("Lottery")).getByRole("button", { name: "More actions" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Move up" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/superadmin/department-type-groups")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/superadmin/department-type-groups")[0].body).toEqual({ ids: [1, 3, 2, 4, 5, 6] });
  });

  it("deletes only an empty group", async () => {
    const calls = mockFetch({
      ...routes(),
      "DELETE /api/v2/superadmin/department-type-groups/*": { body: { ok: true } },
    });
    renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
    await screen.findByRole("heading", { level: 3, name: "Lottery" });
    await userEvent.click(within(groupHead("Lottery")).getByRole("button", { name: "More actions" }));
    expect(await screen.findByRole("menuitem", { name: "Delete" })).toHaveAttribute("aria-disabled", "true");
    await userEvent.keyboard("{Escape}");
    await userEvent.click(within(groupHead("Car care")).getByRole("button", { name: "More actions" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Delete" }));
    const confirm = await screen.findByRole("dialog", { name: "Delete the group Car care?" });
    await userEvent.click(within(confirm).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, "DELETE /api/v2/superadmin/department-type-groups/6")).toHaveLength(1));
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
