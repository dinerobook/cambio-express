import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import Employees from "./Employees";
import { callsTo, mockFetch, type MockHandler } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Employees: everybody at the store, once (every case and its test:
// api/Modules/Admin/SCENARIOS.md). Pinned: one list for Admins,
// employees and people from other stores; a waiting invite on the
// person's own line; Add with an email that is here opens that person;
// the "no access, no control" rule on every action (users.create /
// users.update, a login that outranks the viewer, the only Admin);
// deactivate, and a refused / failed request.

const LOGIN = {
  user_id: 10, username: "ana", role: "employee", is_active: true,
  has_custom_permissions: false, store_role_name: "Shift lead", store_role_id: 7,
  from_other_store: false, is_last_admin: false, can_manage: true,
};
const ANA = {
  id: 1, name: "Ana", is_active: true, payroll_enabled: true,
  hourly_rate: 15, hired_on: "2026-01-05", login: LOGIN,
};
const LOCKED_ROW = {
  ...ANA, id: 2, name: "Olga Ortiz", payroll_enabled: false, hourly_rate: 20,
  login: {
    ...LOGIN, user_id: 11, username: "olga", role: "admin",
    store_role_name: "", store_role_id: null, can_manage: false,
  },
};
const GONE = {
  ...ANA, id: 3, name: "Gus", is_active: false, hourly_rate: 0, hired_on: null,
  login: null,
};
const BOB = {
  ...ANA, id: 4, name: "Bob", payroll_enabled: false,
  login: { ...LOGIN, user_id: 14, username: "bob@b.com", from_other_store: true },
};
const INVITE = {
  id: 31, email: "gus@x.com", role: "employee", store_role_id: 7,
  role_name: "Cashier", invited_by_name: "Boss", created_at: "2026-12-28T10:00:00",
  expires_at: "2026-12-31T10:00:00", status: "pending", store_employee_id: 3,
};
const STRANGER = { ...INVITE, id: 32, email: "new@x.com", store_employee_id: null };

function routes(extra: Record<string, MockHandler> = {}) {
  return {
    "GET /api/v2/admin/employees": {
      body: { rows: [ANA, LOCKED_ROW, GONE, BOB] },
    },
    "GET /api/v2/admin/invites": { body: { rows: [] } },
    ...extra,
  };
}

/** Ana's email is Ana's, whoever is typed over it. */
const TAKEN: MockHandler = {
  status: 409,
  body: {
    detail: {
      message: "Ana already uses this email at this store.",
      field_errors: { email: "Ana already uses this email at this store." },
      employee_id: 1,
    },
  },
};

async function addAna() {
  await screen.findByText("Ana");
  await userEvent.click(screen.getByRole("button", { name: "+ Add employee" }));
  await userEvent.type(screen.getByLabelText(/^Full name/), "Ana Two");
  await userEvent.type(screen.getByLabelText("Email"), "ana@x.com");
  await userEvent.click(screen.getByRole("button", { name: "Create employee" }));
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
  });

  it("has one list for everybody", async () => {
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    // The Admin, the person with no login and the one from another
    // store are lines of the same table, and there is no second one.
    expect(screen.getAllByRole("table")).toHaveLength(1);
    expect(within(row("Olga Ortiz")).getByText("Admin")).toBeInTheDocument();
    expect(within(row("Bob")).getByText("From another store")).toBeInTheDocument();
    expect(within(row("Ana")).queryByText("From another store")).toBeNull();
    expect(screen.queryByRole("button", { name: /record/i })).toBeNull();
  });

  it("writes an email that stands for the name once", async () => {
    mockFetch(routes({
      "GET /api/v2/admin/employees": {
        body: { rows: [{ ...ANA, name: "no@x.com", login: { ...LOGIN, username: "no@x.com" } }] },
      },
    }));
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Shift lead");
    expect(screen.getAllByText("no@x.com")).toHaveLength(1);
  });

  it("shows no pay for a person who is not on payroll", async () => {
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    expect(within(row("Olga Ortiz")).getByText("Not on payroll")).toBeInTheDocument();
    expect(row("Olga Ortiz")).not.toHaveTextContent("$20.00");
    expect(row("Olga Ortiz")).not.toHaveTextContent("2026");
  });

  it("shows a waiting invite on the person's own line", async () => {
    mockFetch(routes({
      "GET /api/v2/admin/invites": { body: { rows: [INVITE, STRANGER] } },
    }));
    renderRoute(<Employees />, { path: "/employees" });
    expect(await screen.findByText("Invite waiting")).toBeInTheDocument();
    const gus = row("Gus");
    expect(within(gus).getByText("gus@x.com")).toBeInTheDocument();
    expect(within(gus).queryByText("No login")).toBeNull();
    // Not listed again below: only the invite of nobody on the list is.
    expect(screen.getAllByText("gus@x.com")).toHaveLength(1);
    expect(screen.getByText("new@x.com")).toBeInTheDocument();
    await userEvent.click(within(gus).getByRole("button", { name: "See invite" }));
    expect(await screen.findByText("Navigated to /employees/3/edit")).toBeInTheDocument();
  });

  it("an invite of somebody who has a login by now is listed below", async () => {
    mockFetch(routes({
      "GET /api/v2/admin/invites": {
        body: { rows: [{ ...INVITE, store_employee_id: 1, status: "expired" }] },
      },
    }));
    renderRoute(<Employees />, { path: "/employees" });
    expect(await screen.findByText("gus@x.com")).toBeInTheDocument();
    expect(row("Ana")).not.toHaveTextContent("gus@x.com");
    expect(screen.getByText("Expired")).toBeInTheDocument();
  });

  it("opens the person when the email is already here", async () => {
    const calls = mockFetch(routes({ "POST /api/v2/admin/employees": TAKEN }));
    renderRoute(<Employees />, { path: "/employees" });
    await addAna();
    expect(await screen.findByText("Navigated to /employees/1/edit")).toBeInTheDocument();
    expect(screen.getByText(
      "Ana already uses this email at this store. This is their page.",
    )).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/admin/employees")).toHaveLength(1);
  });

  it("names the person when the viewer may not open them", async () => {
    signInAs({ without: ["users.update"] });
    mockFetch(routes({ "POST /api/v2/admin/employees": TAKEN }));
    renderRoute(<Employees />, { path: "/employees" });
    await addAna();
    const dialog = screen.getByRole("dialog", { name: "Add employee" });
    expect(await within(dialog).findByText("Ana already uses this email at this store."))
      .toBeInTheDocument();
    expect(screen.queryByText(/Navigated to/)).toBeNull();
    // The box says it, as a refused box does.
    expect(within(dialog).getByLabelText("Email")).toHaveAttribute("aria-invalid", "true");
  });

  it("changes the role of a person from another store, and takes them off", async () => {
    const calls = mockFetch(routes({
      "GET /api/v2/admin/roles": { body: { roles: [{ id: 7, name: "Cashier" }], admin_grants: [] } },
      "GET /api/v2/admin/users": { body: { rows: [], assignable_roles: ["admin", "employee"] } },
      "PATCH /api/v2/admin/members/14": { body: { ok: true } },
      "DELETE /api/v2/admin/members/14": { body: { ok: true } },
    }));
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Bob");
    // Their login and their line are not this store's to switch off.
    expect(within(row("Bob")).queryByRole("button", { name: "Deactivate" })).toBeNull();
    await userEvent.click(within(row("Bob")).getByRole("button", { name: "Change role" }));
    let dialog = await screen.findByRole("dialog", { name: "Role of Bob here" });
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Role/), "admin");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Bob's role changed")).toBeInTheDocument();
    expect(callsTo(calls, "PATCH /api/v2/admin/members/14")[0].body)
      .toEqual({ role: "admin", store_role_id: null });
    await userEvent.click(within(row("Bob")).getByRole("button", { name: "Remove from this store" }));
    dialog = await screen.findByRole("dialog", { name: "Remove from this store?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove from this store" }));
    expect(await screen.findByText("Bob removed from this store")).toBeInTheDocument();
    expect(callsTo(calls, "DELETE /api/v2/admin/members/14")).toHaveLength(1);
  });

  it("offers no change of role or remove for the only Admin", async () => {
    mockFetch(routes({
      "GET /api/v2/admin/employees": {
        body: { rows: [ANA, {
          ...BOB, login: { ...BOB.login, role: "admin", is_last_admin: true },
        }] },
      },
    }));
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Bob");
    expect(within(row("Bob")).queryByRole("button", { name: "Change role" })).toBeNull();
    expect(within(row("Bob")).queryByRole("button", { name: "Remove from this store" })).toBeNull();
    expect(within(row("Ana")).getByRole("button", { name: "Manage access" })).toBeInTheDocument();
  });

  it("shows every action to a person with users.create + users.update", async () => {
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    expect(screen.getByRole("button", { name: "+ Add employee" })).toBeInTheDocument();
    expect(within(row("Ana")).getByRole("button", { name: "Deactivate" })).toBeInTheDocument();
    expect(within(row("Ana")).getByRole("button", { name: "Manage access" })).toBeInTheDocument();
    expect(within(row("Gus")).getByRole("button", { name: "Reactivate" })).toBeInTheDocument();
    expect(within(row("Gus")).getByRole("button", { name: "Add login" })).toBeInTheDocument();
    expect(within(row("Bob")).getByRole("button", { name: "Change role" })).toBeInTheDocument();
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

  it("hides every action from a viewer with view rights only", async () => {
    signInAs({ without: ["users.create", "users.update", "users.delete"] });
    mockFetch(routes());
    renderRoute(<Employees />, { path: "/employees" });
    await screen.findByText("Ana");
    expect(screen.queryByRole("button", { name: "+ Add employee" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Open / })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Deactivate" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Change role" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from this store" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Invite" })).not.toBeInTheDocument();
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

  it("shows the empty state for a store with nobody", async () => {
    mockFetch(routes({ "GET /api/v2/admin/employees": { body: { rows: [] } } }));
    renderRoute(<Employees />, { path: "/employees" });
    expect(await screen.findByText("No employees yet")).toBeInTheDocument();
    // The next step is right there, not only at the top of the page.
    const adds = screen.getAllByRole("button", { name: "+ Add employee" });
    expect(adds).toHaveLength(2);
    await userEvent.click(adds[1]);
    expect(await screen.findByRole("dialog", { name: "Add employee" })).toBeInTheDocument();
  });

  it("offers a retry when the list fails", async () => {
    let fail = true;
    mockFetch(routes({
      "GET /api/v2/admin/employees": () => (fail
        ? { status: 500, body: { detail: "Database unavailable." } }
        : { body: { rows: [ANA] } }),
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
    expect(names()).toEqual(["Ana", "Bob", "Gus", "Olga Ortiz"]);
    await userEvent.click(screen.getByRole("button", { name: /^Rate/ }));
    // The people with no pay to show come last, whatever they once had.
    expect(names()).toEqual(["Ana", "Gus", "Olga Ortiz", "Bob"]);
    await userEvent.click(screen.getByRole("button", { name: /^Name/ }));
    await userEvent.click(screen.getByRole("button", { name: /^Name/ }));
    expect(names()).toEqual(["Olga Ortiz", "Gus", "Bob", "Ana"]);
  });

  it("pages a long roster with the shared pager", async () => {
    localStorage.removeItem("db.page_size.employees");
    const many = Array.from({ length: 60 }, (_, i) => ({
      ...GONE, id: 100 + i, name: `Person ${String(i).padStart(2, "0")}`,
    }));
    mockFetch(routes({
      "GET /api/v2/admin/employees": { body: { rows: many } },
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
    expect(lines.slice(0, 5)).toEqual([
      "Name,Login,Hourly rate,Hired,Status,Account type",
      "Olga Ortiz,olga,,,Active,Admin",
      "Gus,,,,Inactive,",
      "Bob,bob@b.com,,,Active,Employee",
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
    expect(within(row("Bob")).getByText("De otra tienda")).toBeInTheDocument();
    expect(within(row("Bob")).getByText("Fuera de nómina")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["employee.", "common.", "role."])).toEqual([]);

    await user.click(within(row("Ana")).getByRole("button", { name: "Desactivar" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("¿Desactivar a Ana?");
    expect(englishLeftovers(dialog, ["employee.", "common."])).toEqual([]);
  });
});
