import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import Gate from "../components/Gate";
import { filterNavForRole, SUPPORT_LINK } from "../components/navConfig";
import AdminDataExport from "../routes/AdminDataExport";
import AdminUserForm from "../routes/AdminUserForm";
import { ACCOUNTANT_PAGES, canAccessWith, homePathFor } from "./access";
import { setCurrentIdentity } from "./auth";
import { accountTypeLabel } from "./permissions";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRouteWithGuard } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";

// The Accountant (idea D1): a view-only sign-in for the store's
// bookkeeper or CPA. The server holds the real lock (fixed grants +
// a route list, tests/Core/test_accountant_role.py); these pin the
// SPA side of "no access, no control": the accountant is only ever
// shown Reports, the monthly P&L, the tax pack and their own
// account, lands on Reports, and the people who manage them get a
// role picker that never offers access the server would refuse.

const accountant = {
  role: "accountant",
  permissions: ["monthly.read", "reports.read"],
};

function signInAccountant() {
  setCurrentIdentity({ ...TEST_ADMIN, ...accountant });
}

afterEach(() => { vi.unstubAllGlobals(); });

describe("accountant page access", () => {
  it("opens reports, the monthly P&L, the tax pack and their own account", () => {
    for (const to of [
      "/reports", "/reports/sales-by-company", "/monthly",
      "/admin/data-export", "/settings/profile", "/settings/security",
      "/account/activity", "/account/sessions",
    ]) {
      expect(canAccessWith(accountant, to), to).toBe(true);
    }
  });

  it("is refused everything else, open pages included", () => {
    for (const to of [
      "/dashboard", "/hub/msb", "/daily", "/daily/edit", "/monthly/edit",
      "/monthly/categories", "/transfers", "/customers", "/batches",
      "/bank-transactions", "/employees", "/team/roles", "/timeclock",
      "/settings/general", "/settings/money-services", "/settings/billing",
      "/admin/audit-log", "/store-reports", "/account/notifications",
      "/account/tickets", "/superadmin/stores",
    ]) {
      expect(canAccessWith(accountant, to), to).toBe(false);
    }
  });

  it("an admin keeps every page they had, the audit log included", () => {
    const admin = { role: "admin", permissions: TEST_ADMIN.permissions };
    for (const to of ["/dashboard", "/admin/audit-log", "/monthly/edit", "/account/notifications"]) {
      expect(canAccessWith(admin, to), to).toBe(true);
    }
  });

  it("every listed page is a real route the table covers", () => {
    for (const p of ACCOUNTANT_PAGES) {
      expect(canAccessWith(accountant, p.replace("/*", "/x")), p).toBe(true);
    }
  });

  it("lands on Reports; everyone else on the dashboard when they hold it", () => {
    expect(homePathFor(accountant)).toBe("/reports");
    expect(homePathFor({ role: "admin", permissions: ["dashboard.read"] })).toBe("/dashboard");
    // Without the dashboard box: the first store page they may open.
    expect(homePathFor({ role: "employee", permissions: ["transfers.read"] })).toBe("/transfers");
    expect(homePathFor({ role: "employee", permissions: [] })).toBe("/settings/profile");
  });
});

function Where() {
  return <p>At {useLocation().pathname}</p>;
}

describe("Gate for an accountant", () => {
  it("sends a refused page to Reports, never to a dashboard that would bounce again", () => {
    signInAccountant();
    render(
      <MemoryRouter initialEntries={["/transfers"]}>
        <Routes>
          <Route path="/reports" element={<Where />} />
          <Route path="/dashboard" element={<Where />} />
          <Route path="*" element={<Gate><p>Protected page</p></Gate>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("At /reports")).toBeInTheDocument();
    expect(screen.queryByText("Protected page")).not.toBeInTheDocument();
  });

  it("lets them open the monthly P&L", () => {
    signInAccountant();
    render(
      <MemoryRouter initialEntries={["/monthly"]}>
        <Routes>
          <Route path="*" element={<Gate><p>Protected page</p></Gate>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("Protected page")).toBeInTheDocument();
  });
});

describe("accountant sidebar", () => {
  it("shows MSB reports, Reports (with the P&L and tax pack) and Account only", () => {
    // MSB reports sits in the MSB group (owner, 2026-11-19); the rest
    // of the accountant's pages keep their own Reports menu.
    const groups = filterNavForRole("accountant", accountant.permissions, []);
    expect(groups.map((g) => g.title)).toEqual(["MSB", "Reports", "Account"]);
    expect(groups[0].items.map((i) => i.to)).toEqual(["/reports"]);
    const reports = groups[1].items.map((i) => i.to);
    expect(reports).toEqual(["/monthly", "/admin/data-export"]);
    const account = groups[2].items.map((i) => i.to);
    // Settings opens from the user menu, not the sidebar (2026-12-04).
    expect(account).toEqual(["/account/activity", "/account/sessions"]);
    expect(canAccessWith(accountant, SUPPORT_LINK.to)).toBe(false);
  });

  it("an admin finds each report center in its business's group", () => {
    const groups = filterNavForRole("admin", TEST_ADMIN.permissions, ["module_day_close"]);
    const to = (title: string) => groups.find((g) => g.title === title)?.items.map((i) => i.to);
    expect(to("MSB")).toContain("/reports");
    expect(to("Retail")).toContain("/store-reports");
    expect(groups.map((g) => g.title)).not.toContain("Reports");
  });

  it("names the role Accountant on team lists", () => {
    expect(accountTypeLabel("accountant")).toBe("Accountant");
    expect(accountTypeLabel("employee")).toBe("Employee");
  });
});

describe("Data export for an accountant", () => {
  beforeEach(() => {
    mockFetch({
      "GET /api/v2/admin/tax-export/years": { body: { years: [2025], default_year: 2025 } },
    });
  });

  function renderPage() {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={qc}>
        <MemoryRouter><AdminDataExport /></MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it("shows the tax pack and report CSVs, hides downloads the server would refuse", () => {
    signInAccountant();
    renderPage();
    expect(screen.getByText("Year-end tax pack (ZIP)")).toBeInTheDocument();
    expect(screen.getByText("Transfers (custom range)")).toBeInTheDocument();
    expect(screen.getByText("Journal entries (accounting)")).toBeInTheDocument();
    expect(screen.queryByText("Customer directory")).toBeNull();
    expect(screen.queryByText("Time-clock entries (custom range)")).toBeNull();
    expect(screen.queryByText("Audit log")).toBeNull();
  });

  it("an admin still sees every download", () => {
    renderPage();
    for (const title of [
      "Year-end tax pack (ZIP)", "Customer directory",
      "Time-clock entries (custom range)", "Audit log",
    ]) {
      expect(screen.getByText(title)).toBeInTheDocument();
    }
  });
});

describe("adding an accountant on Team", () => {
  // Accountant is an ordinary store role since 2026-12-08: it is picked
  // from the one Role picker like any other, and sent as store_role_id.
  const ACCOUNTANT = { id: 7, name: "Accountant", member_count: 0, matrix: {
    reports: { create: false, read: true, update: false, delete: false },
    monthly: { create: false, read: true, update: false, delete: false },
  } };
  function routes(assignable: string[]) {
    return {
      "GET /api/v2/admin/users": { body: { rows: [], assignable_roles: assignable } },
      "GET /api/v2/auth/session-status": { body: {} },
      "GET /api/v2/admin/roles": { body: { resources: ["reports", "monthly"], actions: ["create", "read", "update", "delete"], roles: [ACCOUNTANT] } },
      "GET /api/v2/admin/store-permissions": {
        body: { roles: [], editable_roles: [], resources: [], actions: [], matrix: {}, has_overrides: [] },
      },
      "POST /api/v2/auth/refresh": { status: 401, body: {} },
      "POST /api/v2/admin/users": { body: { id: 31, username: "cpa@example.com" } },
    };
  }

  it("an admin picks the Accountant role and it is sent as the store role", async () => {
    const calls = mockFetch(routes(["admin", "employee"]));
    const user = userEvent.setup();
    renderRouteWithGuard(<AdminUserForm />, { path: "/admin/users/new" });
    await user.type(await screen.findByLabelText(/^Email/), "cpa@example.com");
    // Every new login has a name (owner, 2026-12-06).
    await user.type(screen.getByLabelText(/^Full name/), "Pat Books");
    await user.type(screen.getByLabelText(/^Password/), "ledger-pass-1");
    const picker = screen.getByLabelText(/^Role/);
    await screen.findByRole("option", { name: "Accountant" });
    await user.selectOptions(picker, "saved:7");
    await user.click(screen.getByRole("button", { name: "Create user" }));
    expect(await screen.findByText("Navigated to /employees")).toBeInTheDocument();
    const body = callsTo(calls, "POST /api/v2/admin/users")[0].body as Record<string, unknown>;
    expect(body).toMatchObject({ email: "cpa@example.com", role: "employee", store_role_id: 7 });
    expect(body).not.toHaveProperty("permissions");
  });

  it("asks for a role before a new login is made", async () => {
    const calls = mockFetch(routes(["admin", "employee"]));
    const user = userEvent.setup();
    renderRouteWithGuard(<AdminUserForm />, { path: "/admin/users/new" });
    await user.type(await screen.findByLabelText(/^Email/), "cpa@example.com");
    await user.type(screen.getByLabelText(/^Full name/), "Pat Books");
    await user.type(screen.getByLabelText(/^Password/), "ledger-pass-1");
    await user.click(screen.getByRole("button", { name: "Create user" }));
    expect(await screen.findAllByText("Choose a role")).not.toHaveLength(0);
    expect(callsTo(calls, "POST /api/v2/admin/users")).toHaveLength(0);
  });

  it("offers Admin only to someone who may hand it out", async () => {
    mockFetch(routes(["employee"]));
    renderRouteWithGuard(<AdminUserForm />, { path: "/admin/users/new" });
    const picker = await screen.findByLabelText(/^Role/);
    await screen.findByRole("option", { name: "Accountant" });
    expect(within(picker).queryByRole("option", { name: "Admin (full access)" })).toBeNull();
  });
});
