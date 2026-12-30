import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import Gate from "../components/Gate";
import { filterNavForRole, SUPPORT_LINK } from "../components/navConfig";
import AdminDataExport from "../routes/AdminDataExport";
import AdminUserForm from "../routes/AdminUserForm";
import { ACCOUNTANT_PAGES, canAccessWith } from "./access";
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
  permissions: ["monthly.read", "reports.read", "retail_pl.read", "expenses.read"],
};

function signInAccountant() {
  setCurrentIdentity({ ...TEST_ADMIN, ...accountant });
}

afterEach(() => { vi.unstubAllGlobals(); });

describe("accountant page access", () => {
  it("opens reports, each business's P&L, the tax pack and their own account", () => {
    for (const to of [
      "/reports", "/reports/sales-by-company", "/monthly",
      "/retail-pl", "/store-book/expenses",
      "/admin/data-export", "/settings/profile", "/settings/security",
      "/account/activity", "/account/sessions",
    ]) {
      expect(canAccessWith(accountant, to), to).toBe(true);
    }
  });

  it("is refused everything else, open pages included", () => {
    for (const to of [
      "/dashboard", "/hub/msb", "/daily", "/daily/edit", "/monthly/edit",
      "/store-book", "/account/chart-of-accounts",
      "/account/categories", "/transfers", "/customers", "/batches",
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
});

function Where() {
  return <p>At {useLocation().pathname}</p>;
}

describe("Gate for an accountant", () => {
  it("points a refused page home to Reports, never to a dashboard that would refuse again", () => {
    signInAccountant();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/transfers"]}>
          <Routes>
            <Route path="/reports" element={<Where />} />
            <Route path="/dashboard" element={<Where />} />
            <Route path="*" element={<Gate><p>Protected page</p></Gate>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByRole("heading", { name: "You don't have access to this page" }))
      .toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to my home page" }))
      .toHaveAttribute("href", "/reports");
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
    const groups = filterNavForRole("accountant", accountant.permissions, ["module_money_services"]);
    expect(groups.map((g) => g.title)).toEqual(["MSB", "Reports", "Account"]);
    expect(groups[0].items.map((i) => i.to)).toEqual(["/reports"]);
    const reports = groups[1].items.map((i) => i.to);
    expect(reports).toEqual(["/monthly", "/admin/data-export"]);
    const account = groups[2].items.map((i) => i.to);
    // Settings opens from the user menu, not the sidebar (2026-12-04).
    expect(account).toEqual(["/account/activity", "/account/sessions"]);
    expect(canAccessWith(accountant, SUPPORT_LINK.to)).toBe(false);
  });

  it("shows a shop's accountant the Retail P&L, and nothing of money services", () => {
    const groups = filterNavForRole("accountant", accountant.permissions, ["module_day_close"]);
    expect(groups.map((g) => g.title)).toEqual(["Retail", "Reports", "Account"]);
    // The Daily book's link opens the one tab they may read.
    expect(groups[0].items.map((i) => i.to)).toEqual(["/store-book/expenses", "/retail-pl"]);
    expect(groups[1].items.map((i) => i.to)).toEqual(["/admin/data-export"]);
  });

  it("an admin finds each report center in its business's group", () => {
    const groups = filterNavForRole(
      "admin", TEST_ADMIN.permissions, ["module_day_close", "module_money_services"]);
    const to = (title: string) => groups.find((g) => g.title === title)?.items.map((i) => i.to);
    expect(to("MSB")).toContain("/reports");
    expect(to("Retail")).toContain("/store-reports");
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

describe("giving a login the Accountant role", () => {
  // Accountant is an ordinary store role since 2026-12-08: it is picked
  // from the one Role picker like any other, and saved as the login's
  // store role. Logins are made by invitation (owner, 2026-12-09), so
  // the picker lives on a login's page.
  const ACCOUNTANT = { id: 7, name: "Accountant", member_count: 0, matrix: {
    reports: { create: false, read: true, update: false, delete: false },
    monthly: { create: false, read: true, update: false, delete: false },
  } };
  const PAT = {
    id: 31, username: "cpa@example.com", full_name: "Pat Books", role: "employee",
    is_active: true, created_at: "", email: "cpa@example.com",
    has_custom_permissions: false, store_role_id: null,
    store_role_name: "", can_manage: true, is_last_admin: false,
  };
  function routes(assignable: string[]) {
    return {
      "GET /api/v2/admin/users": { body: { rows: [], assignable_roles: assignable } },
      "GET /api/v2/auth/session-status": { body: {} },
      "GET /api/v2/admin/roles": { body: { resources: ["reports", "monthly"], actions: ["create", "read", "update", "delete"], roles: [ACCOUNTANT] } },
      "GET /api/v2/admin/store-permissions": {
        body: { roles: [], editable_roles: [], resources: [], actions: [], matrix: {}, has_overrides: [] },
      },
      "GET /api/v2/admin/users/31": { body: { user: PAT } },
      "GET /api/v2/admin/users/31/permissions": {
        body: { matrix: {}, has_overrides: false, resources: [], actions: [] },
      },
      "POST /api/v2/auth/refresh": { status: 401, body: {} },
      "PATCH /api/v2/admin/users/31": { body: PAT },
      "PUT /api/v2/admin/users/31/role": { body: { user_id: 31, store_role_id: 7, store_role_name: "Accountant" } },
      "GET /api/v2/admin/employees": { body: { rows: [] } },
    };
  }
  const renderPat = () => renderRouteWithGuard(<AdminUserForm />, {
    path: "/admin/users/:uid/edit", at: "/admin/users/31/edit",
  });

  it("an admin picks the Accountant role and it is saved as the store role", async () => {
    const calls = mockFetch(routes(["admin", "employee"]));
    const user = userEvent.setup();
    renderPat();
    await screen.findByText("cpa@example.com");
    const picker = screen.getByLabelText(/^Role/);
    await screen.findByRole("option", { name: "Accountant" });
    await user.selectOptions(picker, "saved:7");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Navigated to /employees")).toBeInTheDocument();
    const body = callsTo(calls, "PUT /api/v2/admin/users/31/role")[0].body as Record<string, unknown>;
    expect(body).toEqual({ role_id: 7 });
  });

  it("offers Admin only to someone who may hand it out", async () => {
    mockFetch(routes(["employee"]));
    renderPat();
    const picker = await screen.findByLabelText(/^Role/);
    await screen.findByRole("option", { name: "Accountant" });
    expect(within(picker).queryByRole("option", { name: "Admin (full access)" })).toBeNull();
  });
});
