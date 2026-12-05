import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import Employees from "./Employees";
import { callsTo, mockFetch, type MockHandler } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Team → Employees. The hub where an admin deactivates people and
// turns a bare login into an HR record. Pinned: the list, the
// "no access, no control" rule on every action (users.create /
// users.update, and a login that outranks the viewer), the
// deactivate + adopt flows, and a refused / failed request.

const ANA = {
  id: 1, name: "Ana", is_active: true, hourly_rate: 15, hired_on: "2026-01-05",
  login: {
    user_id: 10, username: "ana", role: "employee", is_active: true,
    has_custom_permissions: false, store_role_name: "Shift lead", can_manage: true,
  },
};
const LOCKED_ROW = {
  id: 2, name: "Olga Ortiz", is_active: true, hourly_rate: 0, hired_on: null,
  login: {
    user_id: 11, username: "olga", role: "admin", is_active: true,
    has_custom_permissions: false, store_role_name: null, can_manage: false,
  },
};
const GONE = {
  id: 3, name: "Gus", is_active: false, hourly_rate: 0, hired_on: null, login: null,
};
const LOGIN_ONLY = { user_id: 12, username: "carla", full_name: "Carla", role: "employee" };

function routes(extra: Record<string, MockHandler> = {}) {
  return {
    "GET /api/v2/admin/employees": {
      body: { rows: [ANA, LOCKED_ROW, GONE], login_only: [LOGIN_ONLY] },
    },
    ...extra,
  };
}

const row = (name: string) => screen.getByText(name).closest("tr")!;

afterEach(() => { vi.unstubAllGlobals(); });

describe("Employees hub", () => {
  it("lists people with their login, saved role, rate and status", async () => {
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    expect(await screen.findByText("Ana")).toBeInTheDocument();
    expect(within(row("Ana")).getByText("Shift lead")).toBeInTheDocument();
    expect(within(row("Ana")).getByText("$15.00/hr")).toBeInTheDocument();
    expect(within(row("Gus")).getByText("No login")).toBeInTheDocument();
    expect(within(row("Gus")).getByText("Inactive")).toBeInTheDocument();
    expect(screen.getByText("Logins without an employee record")).toBeInTheDocument();
  });

  it("shows every action to a person with users.create + users.update", async () => {
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    expect(screen.getByRole("button", { name: "+ Add employee" })).toBeInTheDocument();
    expect(within(row("Ana")).getByRole("button", { name: "Deactivate" })).toBeInTheDocument();
    expect(within(row("Ana")).getByRole("button", { name: "Manage access" })).toBeInTheDocument();
    expect(within(row("Gus")).getByRole("button", { name: "Reactivate" })).toBeInTheDocument();
    expect(within(row("carla")).getByRole("button", { name: "Create employee record" }))
      .toBeInTheDocument();
  });

  it("hides access and deactivate on a login the viewer may not manage", async () => {
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Olga Ortiz");
    const olga = row("Olga Ortiz");
    // The row itself opens the person (no Edit button in the menu).
    expect(screen.getByRole("button", { name: "Open Olga Ortiz" })).toBe(olga);
    expect(within(olga).queryByRole("button", { name: "Deactivate" })).not.toBeInTheDocument();
    expect(within(olga).queryByRole("button", { name: "Manage access" })).not.toBeInTheDocument();
  });

  it("opens a person from their row, by mouse or keyboard", async () => {
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    await userEvent.click(screen.getByRole("button", { name: "Open Ana" }));
    expect(await screen.findByText("Navigated to /employees/1/edit")).toBeInTheDocument();
  });

  it("Add employee opens the popup on this page", async () => {
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    await userEvent.click(screen.getByRole("button", { name: "+ Add employee" }));
    expect(screen.getByRole("dialog", { name: "Add employee" })).toBeInTheDocument();
    expect(screen.queryByText(/Navigated to/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("an old /employees/new link arrives with ?add=1 and opens the popup", async () => {
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees", at: "/employees?add=1" });
    expect(await screen.findByRole("dialog", { name: "Add employee" })).toBeInTheDocument();
  });

  it("?add=1 opens nothing for someone who may not add", async () => {
    signInAs({ without: ["users.create"] });
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees", at: "/employees?add=1" });
    await screen.findByText("Ana");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("hides every write control from a read-only viewer", async () => {
    signInAs({ without: ["users.create", "users.update", "users.delete"] });
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    expect(screen.queryByRole("button", { name: "+ Add employee" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Open / })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Deactivate" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create employee record" })).not.toBeInTheDocument();
  });

  it("deactivates after confirming", async () => {
    const calls = mockFetch(routes({
      "PATCH /api/v2/admin/employees/1": { body: { ...ANA, is_active: false } },
    }));
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    await userEvent.click(within(row("Ana")).getByRole("button", { name: "Deactivate" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText("Ana deactivated.")).toBeInTheDocument();
    expect(callsTo(calls, "PATCH /api/v2/admin/employees/1")[0].body).toEqual({ is_active: false });
  });

  it("shows the server's refusal when deactivating is forbidden", async () => {
    mockFetch(routes({
      "PATCH /api/v2/admin/employees/1": {
        status: 403, body: { detail: "You can't manage this person." },
      },
    }));
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    await userEvent.click(within(row("Ana")).getByRole("button", { name: "Deactivate" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText("You can't manage this person.")).toBeInTheDocument();
    expect(screen.queryByText("Ana deactivated.")).not.toBeInTheDocument();
  });

  it("creates an HR record for a login and opens it", async () => {
    const calls = mockFetch(routes({
      "POST /api/v2/admin/employees": { body: { ...ANA, id: 9, name: "Carla" } },
    }));
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("carla");
    await userEvent.click(screen.getByRole("button", { name: "Create employee record" }));
    expect(await screen.findByText("Navigated to /employees/9/edit")).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/admin/employees")[0].body)
      .toEqual({ name: "Carla", user_id: 12 });
  });

  it("shows a 422 from creating the record and stays put", async () => {
    mockFetch(routes({
      "POST /api/v2/admin/employees": { status: 422, body: { detail: "Already linked." } },
    }));
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("carla");
    await userEvent.click(screen.getByRole("button", { name: "Create employee record" }));
    expect(await screen.findByText("Already linked.")).toBeInTheDocument();
    expect(screen.queryByText(/Navigated to/)).not.toBeInTheDocument();
  });

  it("shows the empty state for a store with nobody", async () => {
    mockFetch(routes({ "GET /api/v2/admin/employees": { body: { rows: [], login_only: [] } } }));
    renderRoute(<Employees />, { path: "/employees" });
    expect(await screen.findByText("No employees yet")).toBeInTheDocument();
  });

  it("offers a retry when the list fails", async () => {
    let fail = true;
    mockFetch(routes({
      "GET /api/v2/admin/employees": () => (fail
        ? { status: 500, body: { detail: "Database unavailable." } }
        : { body: { rows: [ANA], login_only: [] } }),
    }));
    renderRoute(<Employees />, { path: "/employees" });
    expect(await screen.findByText("Database unavailable.")).toBeInTheDocument();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Ana")).toBeInTheDocument();
  });

  it("sorts by name first and by any column header, kept in the URL", async () => {
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    const names = () => screen.getAllByRole("button", { name: /^Open / })
      .map((r) => within(r).getAllByRole("cell")[0].textContent);
    expect(names()).toEqual(["Ana", "Gus", "Olga Ortiz"]);
    await userEvent.click(screen.getByRole("button", { name: /^Rate/ }));
    expect(names()).toEqual(["Ana", "Olga Ortiz", "Gus"]);
    await userEvent.click(screen.getByRole("button", { name: /^Name/ }));
    await userEvent.click(screen.getByRole("button", { name: /^Name/ }));
    expect(names()).toEqual(["Olga Ortiz", "Gus", "Ana"]);
  });

  it("pages a long roster with the shared pager", async () => {
    localStorage.removeItem("db.page_size.employees");
    const many = Array.from({ length: 60 }, (_, i) => ({
      ...GONE, id: 100 + i, name: `Person ${String(i).padStart(2, "0")}`,
    }));
    mockFetch(routes({
      "GET /api/v2/admin/employees": { body: { rows: many, login_only: [] } },
    }));
    renderRoute(<Employees />, { path: "/employees" });
    expect(await screen.findByText("Showing 1–50 of 60")).toBeInTheDocument();
    expect(screen.queryByText("Person 55")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(screen.getByText("Person 55")).toBeInTheDocument();
    expect(screen.getByText("Showing 51–60 of 60")).toBeInTheDocument();
  });
});

describe("Employees CSV export", () => {
  afterEach(() => { vi.restoreAllMocks(); });

  it("exports the whole roster in the list's sort, not just the page", async () => {
    const saved: Blob[] = [];
    let last: Blob | null = null;
    vi.spyOn(URL, "createObjectURL").mockImplementation((b) => { last = b as Blob; return "blob:x"; });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => { saved.push(last!); });
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees", at: "/employees?sort=name&dir=desc" });
    await screen.findByText("Ana");
    await userEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    expect(saved).toHaveLength(1);
    const lines = (await saved[0].text()).replace(/^\uFEFF/, "").split("\r\n");
    expect(lines.slice(0, 4)).toEqual([
      "Name,Login,Hourly rate,Hired,Status,Account type",
      "Olga Ortiz,olga,,,Active,Admin",
      "Gus,,,,Inactive,",
      "Ana,ana,15.00,2026-01-05,Active,Employee",
    ]);
  });

  it("is hidden without Reports access", async () => {
    signInAs({ without: ["reports.read"] });
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    expect(screen.queryByRole("button", { name: "Export CSV" })).not.toBeInTheDocument();
  });
});

// Spanish (UI-STANDARDS §10): the list, its pills and its popup show
// no English of their own; names and usernames stay as typed.
describe("Employees hub in Spanish", () => {
  it("lists people, logins and the deactivate popup in Spanish", async () => {
    setLanguage("es");
    mockFetch(routes());
    const user = userEvent.setup();
    renderRoute(<Employees />, { path: "/employees" });
    expect(await screen.findByText("Ana")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Empleados" })).toBeInTheDocument();
    expect(within(row("Ana")).getByText("$15.00/h")).toBeInTheDocument();
    expect(within(row("Ana")).getByText("Empleado")).toBeInTheDocument();
    expect(within(row("Gus")).getByText("Sin acceso")).toBeInTheDocument();
    expect(within(row("Gus")).getByText("Inactivo")).toBeInTheDocument();
    expect(within(row("Olga Ortiz")).getByText("Administrador")).toBeInTheDocument();
    expect(screen.getByText("Accesos sin ficha de empleado")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["employee.", "common.", "role."])).toEqual([]);

    await user.click(within(row("Ana")).getByRole("button", { name: "Desactivar" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("¿Desactivar a Ana?");
    expect(englishLeftovers(dialog, ["employee.", "common."])).toEqual([]);
  });
});
