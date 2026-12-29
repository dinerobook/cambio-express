import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import Gate from "./Gate";
import RequireAuth from "./RequireAuth";
import { getCurrentIdentity } from "../lib/auth";
import { mockFetch } from "../test/fetchMock";
import { signInAs } from "../test/renderRoute";
import { filterNavForRole } from "./navConfig";
import { isStorePageForPlatform } from "../lib/access";

// The two route guards. <Gate> reads lib/access.ts for every authed
// route; <RequireAuth> recovers a session from the refresh cookie
// when the identity cache was wiped (iOS PWAs) and otherwise sends
// the person to /login remembering where they were going.

function Where() {
  const loc = useLocation();
  const from = (loc.state as { from?: string } | null)?.from;
  return <p>At {loc.pathname}{from ? ` from ${from}` : ""}</p>;
}

function renderGuard(guard: "gate" | "auth", at: string) {
  const Guard = guard === "gate" ? Gate : RequireAuth;
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[at]}>
        <Routes>
          <Route path="/login" element={<Where />} />
          <Route path="/dashboard" element={<Where />} />
          <Route path="*" element={<Guard><p>Protected page</p></Guard>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function signOut() {
  window.localStorage.removeItem("db.identity");
}

afterEach(() => { vi.unstubAllGlobals(); });

describe("Gate", () => {
  it("lets a person with the route's permission through", () => {
    renderGuard("gate", "/transfers");
    expect(screen.getByText("Protected page")).toBeInTheDocument();
  });

  // Owner, 2026-12-09: a refused page says why, with the way home,
  // instead of a silent jump to the dashboard.
  it("shows the no-access page to a person without the permission", () => {
    signInAs({ without: ["transfers.read"] });
    renderGuard("gate", "/transfers");
    expect(screen.getByRole("heading", { name: "You don't have access to this page" }))
      .toBeInTheDocument();
    expect(screen.getByText("403")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to my home page" }))
      .toHaveAttribute("href", "/dashboard");
    expect(screen.queryByText("Protected page")).not.toBeInTheDocument();
  });

  it("payroll needs its own box: time clock rights alone don't open it", () => {
    signInAs({ role: "employee", without: ["payroll.update"] });
    renderGuard("gate", "/admin/timeclock");
    expect(screen.getByRole("heading", { name: "You don't have access to this page" }))
      .toBeInTheDocument();
  });

  it("tells a superadmin with no store that a store page belongs to a store", () => {
    signInAs({ role: "superadmin", store_id: null, permissions: [] });
    for (const path of ["/transfers", "/transfers/12", "/settings/billing", "/daily"]) {
      const { unmount } = renderGuard("gate", path);
      expect(screen.getByRole("heading", { name: "This page belongs to a store" }))
        .toBeInTheDocument();
      expect(screen.getByRole("link", { name: "Open Stores" }))
        .toHaveAttribute("href", "/superadmin/stores");
      expect(screen.queryByText("Protected page")).not.toBeInTheDocument();
      unmount();
    }
  });

  it("still lets a superadmin open the platform's own pages and their personal ones", () => {
    signInAs({ role: "superadmin", store_id: null, permissions: [] });
    for (const path of ["/superadmin/stores", "/settings/profile", "/admin/audit-log"]) {
      const { unmount } = renderGuard("gate", path);
      expect(screen.getByText("Protected page")).toBeInTheDocument();
      unmount();
    }
  });

  it("sends a superadmin on /dashboard to the platform dashboard", () => {
    signInAs({ role: "superadmin", store_id: null, permissions: [] });
    render(
      <MemoryRouter initialEntries={["/dashboard"]}>
        <Routes>
          <Route path="/superadmin/dashboard" element={<Where />} />
          <Route path="*" element={<Gate><p>Protected page</p></Gate>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("At /superadmin/dashboard")).toBeInTheDocument();
  });

  // Signing in puts everyone on /dashboard; a role without that box is
  // no mistake of the person (owner, 2026-12-28: they see what their
  // role gives), so they land on their own first page, not on a 403.
  // Which page that is: `lib/home.test.ts`.
  it.each([
    ["only fuel invoices", ["fuel_invoices.read"], ["module_day_close", "fuel_book"], "/fuel/invoices"],
    ["Fuel where the store switched it off", ["fuel.read"], ["module_day_close"], "/settings/profile"],
    ["the store's modules not loading", ["fuel.read"], null, "/fuel"],
    ["no box at all", [], ["module_day_close"], "/settings/profile"],
  ])("lands someone with no dashboard, %s, on their first page", async (_who, permissions, features, page) => {
    signInAs({ role: "employee", permissions });
    mockFetch({
      "GET /api/v2/auth/session-status": features ? { body: { features } } : { status: 500, body: {} },
    });
    function Landed() {
      const { pathname, state } = useLocation();
      return <p>At {pathname} {JSON.stringify(state)}</p>;
    }
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={[{ pathname: "/dashboard", state: { pickStore: true } }]}>
          <Routes>
            <Route path="/dashboard" element={<Gate><p>Protected page</p></Gate>} />
            <Route path="*" element={<Landed />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    // The shell still gets to offer the person's other stores.
    expect(await screen.findByText(`At ${page} {"pickStore":true}`)).toBeInTheDocument();
  });

  it("a superadmin signed in as a store opens its pages as before", () => {
    signInAs({ role: "superadmin", store_id: 7, permissions: [] });
    renderGuard("gate", "/transfers");
    expect(screen.getByText("Protected page")).toBeInTheDocument();
  });

  it("refuses a route missing from the access table (fail closed)", () => {
    renderGuard("gate", "/not-a-real-page");
    expect(screen.getByRole("heading", { name: "You don't have access to this page" }))
      .toBeInTheDocument();
  });

  it("sends a signed-out visitor to login", () => {
    signOut();
    renderGuard("gate", "/transfers");
    expect(screen.getByText("At /login")).toBeInTheDocument();
  });
});

describe("RequireAuth", () => {
  it("renders the page at once when the identity is cached", () => {
    const calls = mockFetch({});
    renderGuard("auth", "/transfers");
    expect(screen.getByText("Protected page")).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("recovers the session from the refresh cookie", async () => {
    signOut();
    const calls = mockFetch({
      "POST /api/v2/auth/refresh": {
        body: {
          user_id: 7, username: "ana", full_name: "Ana", role: "employee",
          store_id: 1, permissions: ["transfers.read"],
        },
      },
    });
    renderGuard("auth", "/transfers");
    expect(await screen.findByText("Protected page")).toBeInTheDocument();
    expect(calls).toHaveLength(1);
    expect(getCurrentIdentity()?.user_id).toBe(7);
  });

  it("sends the visitor to login, remembering the page, when refresh fails", async () => {
    signOut();
    mockFetch({ "POST /api/v2/auth/refresh": { status: 401, body: { detail: "expired" } } });
    renderGuard("auth", "/transfers?status=sent");
    expect(await screen.findByText("At /login from /transfers?status=sent")).toBeInTheDocument();
    expect(screen.queryByText("Protected page")).not.toBeInTheDocument();
  });

  it("treats a refresh reply without an identity as signed out", async () => {
    signOut();
    mockFetch({ "POST /api/v2/auth/refresh": { body: { ok: true } } });
    renderGuard("auth", "/daily");
    expect(await screen.findByText("At /login from /daily")).toBeInTheDocument();
  });
});

describe("the store-page notice never blocks a platform sidebar link", () => {
  it.each(["superadmin", "staff"])("every %s sidebar link opens", (role) => {
    const identity = { role, store_id: null, permissions: [] as string[] };
    const links = filterNavForRole(role, [], undefined, "backoffice", false)
      .flatMap((g) => [g.to, ...g.items.map((i) => i.to)])
      .filter((to): to is string => typeof to === "string");
    expect(links.length).toBeGreaterThan(0);
    expect(links.filter((to) => isStorePageForPlatform(identity, to))).toEqual([]);
  });
});
