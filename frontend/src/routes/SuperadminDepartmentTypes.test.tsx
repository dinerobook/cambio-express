import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminDepartmentTypes from "./SuperadminDepartmentTypes";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute } from "../test/renderRoute";
import { SEED_TYPES } from "../test/departmentTypes";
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

beforeEach(() => {
  setCurrentIdentity(SA as never);
});
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

function routes() {
  return {
    "GET /api/v2/superadmin/department-types": { body: { types: TYPES } },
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
    });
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
