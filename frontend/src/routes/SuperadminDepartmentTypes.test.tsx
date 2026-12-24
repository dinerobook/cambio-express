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
// list, made simple (2026-12-23): a name, In or Out, and the commission
// a new department starts with. The rules behind it follow.

const SA = {
  user_id: 1, username: "superadmin", full_name: "Owner", role: "superadmin",
  store_id: null,
  permissions: [
    "sa_department_types.read", "sa_department_types.create",
    "sa_department_types.update", "sa_department_types.delete",
  ],
};

const TYPES = [
  ...SEED_TYPES.map((x) => (
    x.key === "merchandise" ? { ...x, department_count: 5, active_department_count: 3 } : x
  )),
  // One the superadmin made, still on a deleted department.
  {
    ...SEED_TYPES[0], id: 40, key: "car_wash", name: "Car wash",
    department_count: 2, active_department_count: 1,
  },
];

beforeEach(() => {
  setCurrentIdentity(SA as never);
});
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

function routes() {
  return {
    "GET /api/v2/superadmin/department-types": {
      body: { types: TYPES, groups: SEED_GROUPS, book_lines: SEED_BOOK_LINES },
    },
    "POST /api/v2/superadmin/department-types": { status: 201, body: { type: TYPES[0] } },
    "PUT /api/v2/superadmin/department-types/*": { body: { type: TYPES[0] } },
  };
}

async function open() {
  renderRoute(<SuperadminDepartmentTypes />, { path: "/superadmin/department-types" });
  await screen.findByRole("table");
}

describe("SuperadminDepartmentTypes", () => {
  it("lists each name with In or Out, what is kept and how many use it", async () => {
    mockFetch(routes());
    await open();
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(
      ["Name", "In or Out", "The store keeps", "Departments", ""],
    );
    const cells = (name: string) => within(screen.getByText(name, { selector: "td" }).closest("tr")!)
      .getAllByRole("cell").slice(1, 4).map((c) => c.textContent);
    expect(cells("Merchandise")).toEqual(["In", "All of it", "3"]);
    expect(cells("Lottery sales")).toEqual(["In", "5%", "0"]);
    expect(cells("Lottery paid out")).toEqual(["Out", "—", "0"]);
    expect(cells("Money orders")).toEqual(["In", "None of it", "0"]);
    expect(cells("Misc")).toEqual(["In or Out", "All of it", "0"]);
  });

  it("deletes only one made here, and only when nothing uses it", async () => {
    mockFetch(routes());
    await open();
    // Every name falls back on a starting one: no Delete on them.
    const del = screen.getAllByRole("button", { name: /^Delete/ });
    expect(del.map((b) => b.textContent)).toEqual(["Delete (used by 2 departments)"]);
    expect(del[0]).toBeDisabled();
  });

  it.each([
    ["all of it", async () => undefined, {
      group_key: "merchandise", revenue_mode: "full_sale", commission_rate: null, allow_tax: true,
      allow_negative_sales: false, book_side: "in",
    }],
    ["a commission", async (d: HTMLElement) => {
      await userEvent.click(within(d).getByRole("checkbox", { name: "The store keeps a commission" }));
      await userEvent.type(within(d).getByLabelText(/^Commission/), "6");
    }, {
      group_key: "merchandise", revenue_mode: "commission_only", commission_rate: 0.06, allow_tax: true,
      allow_negative_sales: false, book_side: "in",
    }],
    ["none of it", async (d: HTMLElement) => {
      await userEvent.click(within(d).getByRole("checkbox", { name: "The store keeps a commission" }));
      await userEvent.type(within(d).getByLabelText(/^Commission/), "0");
    }, {
      group_key: "services", revenue_mode: "pass_through", commission_rate: null, allow_tax: false,
      allow_negative_sales: false, book_side: "in",
    }],
    ["money out", async (d: HTMLElement) => {
      await userEvent.click(within(d).getByRole("radio", { name: /^Out/ }));
      expect(within(d).queryByRole("checkbox")).toBeNull();
    }, {
      group_key: "merchandise", revenue_mode: "full_sale", commission_rate: null, allow_tax: false,
      allow_negative_sales: true, book_side: "out",
    }],
  ])("adds a type: %s", async (_what, answer, rules) => {
    const calls = mockFetch(routes());
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Add type" }));
    const dialog = await screen.findByRole("dialog", { name: "Add type" });
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Propane");
    await answer(dialog);
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/superadmin/department-types")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/superadmin/department-types")[0].body).toEqual({
      name: "Propane", default_track_inventory: false, enable_margin: false, book_line: "", ...rules,
    });
  });

  it("refuses an empty name or percent", async () => {
    const calls = mockFetch(routes());
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Add type" }));
    const dialog = await screen.findByRole("dialog", { name: "Add type" });
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "The store keeps a commission" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(within(dialog).getByText("Give the type a name.")).toBeInTheDocument();
    expect(within(dialog).getByText("Enter the commission as a percent from 0 to 100.")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(0);
  });

  it("edits the name and the starting commission, and sends no other rule", async () => {
    // A rule sent along would change the stores' departments.
    const calls = mockFetch(routes());
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Open Lottery sales" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit department type" });
    // In or Out is said once, when the type is made.
    expect(within(dialog).queryByRole("radio")).toBeNull();
    const percent = within(dialog).getByLabelText(/^Commission/);
    expect(percent).toHaveValue("5");
    await userEvent.clear(percent);
    await userEvent.type(percent, "6");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/superadmin/department-types/3")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/superadmin/department-types/3")[0].body)
      .toEqual({ name: "Lottery sales", commission_rate: 0.06 });
  });

  it("edits a type by its stored name, never the translation", async () => {
    // A Spanish-reading superadmin saving "Mercancía" would rename the
    // type for every store (audit D1).
    setLanguage("es");
    const calls = mockFetch(routes());
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Abrir Mercancía" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText(/^Nombre/)).toHaveValue("Merchandise");
    expect(englishLeftovers(dialog, ["dtype.", "dept."])).toEqual([]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/superadmin/department-types/1")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/superadmin/department-types/1")[0].body)
      .toEqual({ name: "Merchandise" });
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    mockFetch(routes());
    await open();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Tipos de departamento");
    expect(englishLeftovers(document.body, ["dtype.", "dept."])).toEqual([]);
  });
});
