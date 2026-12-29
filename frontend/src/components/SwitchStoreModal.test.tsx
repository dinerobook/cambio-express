import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AppShell from "./AppShell";
import Gate from "./Gate";
import SwitchStoreModal from "./SwitchStoreModal";
import { ToastProvider } from "./ui/Toast";
import { setLanguage } from "../i18n";
import { getCurrentIdentity, getRefreshFallback, setCurrentIdentity } from "../lib/auth";
import { callsTo, mockFetch } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { TEST_ADMIN } from "../test/setup";

// The Switch Store popup, for store members (Auth INVARIANTS "Store
// members") and accountants ("Linked accountant logins"). The server
// decides which stores a sign-in may switch to and refuses the rest
// (tests/Modules/Auth/test_store_members.py,
// test_accountant_store_switch.py); these pin the SPA side: the chip
// shows only with two or more stores, nobody adds a store here, an
// accountant lands on Reports, and a refused switch leaves them where
// they were with the reason.

vi.mock("../api/account", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/account")>();
  return {
    ...real,
    useProfile: () => ({ data: undefined }),
    useSessionStatus: () => ({ data: { store_name: "Alpha Books" } }),
    useStoreInfo: () => ({ data: undefined }),
  };
});
vi.mock("../api/support", () => ({
  useTicketsUnread: () => ({ data: { unread: 0 } }),
}));

const ACCOUNTANT = {
  ...TEST_ADMIN,
  user_id: 41, role: "accountant", store_id: 1,
  permissions: ["monthly.read", "reports.read"],
};

const ALPHA = {
  store_id: 1, name: "Alpha Books", slug: "alpha", address: "1 Main St",
  is_current: true, is_home: false,
};
const BETA = {
  store_id: 2, name: "Beta Books", slug: "beta", address: "2 Oak Ave",
  is_current: false, is_home: false,
};

const SWITCHED_TO_BETA = {
  access_token: "t", store_id: 2, store_name: "Beta Books",
  role: "accountant", expires_in: 1800, user_id: 42,
  username: "cpa@x.example", full_name: "Pat Ledger",
  permissions: ["monthly.read", "reports.read"],
  refresh_jti: "beta-row",
};

function Where() {
  const loc = useLocation();
  return <p data-testid="where">{loc.pathname}</p>;
}

function client() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function renderShell() {
  return render(
    <QueryClientProvider client={client()}>
      <MemoryRouter initialEntries={["/reports"]}>
        <ToastProvider>
          <AppShell><p>page</p></AppShell>
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function renderModal() {
  const onClose = vi.fn();
  render(
    <QueryClientProvider client={client()}>
      <MemoryRouter initialEntries={["/reports"]}>
        <ToastProvider>
          <Routes>
            <Route path="/dashboard" element={<Gate><Where /></Gate>} />
            <Route path="*" element={
              <>
                <SwitchStoreModal open onClose={onClose} />
                <Where />
              </>
            } />
          </Routes>
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return onClose;
}

beforeEach(() => {
  // jsdom has no matchMedia; the install button asks it.
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn(),
  }) as never;
});

afterEach(() => {
  vi.unstubAllGlobals();
  try {
    window.localStorage.removeItem("db.owner_active_store");
    window.localStorage.removeItem("db.refresh_fallback");
  } catch { /* */ }
});

describe("accountant store chip", () => {
  it("shows the current store once the sign-in is linked to two stores", async () => {
    setCurrentIdentity(ACCOUNTANT);
    const calls = mockFetch({
      "GET /api/v2/auth/my-stores": { body: { stores: [ALPHA, BETA] } },
      "GET /api/v2/maintenance-status": { body: { enabled: false, message: "" } },
      "GET /api/v2/*": { body: {} },
    });
    renderShell();
    const chip = await screen.findByRole("button", { name: /Alpha Books/ });
    expect(chip).toHaveAttribute("title", "Switch store");
    expect(callsTo(calls, "GET /api/v2/auth/my-stores")).toHaveLength(1);
  });

  it("stays hidden for a one-store accountant", async () => {
    setCurrentIdentity(ACCOUNTANT);
    const calls = mockFetch({
      "GET /api/v2/auth/my-stores": { body: { stores: [ALPHA] } },
      "GET /api/v2/maintenance-status": { body: { enabled: false, message: "" } },
      "GET /api/v2/*": { body: {} },
    });
    renderShell();
    await waitFor(() =>
      expect(callsTo(calls, "GET /api/v2/auth/my-stores")).toHaveLength(1));
    expect(screen.queryByTitle("Switch store")).not.toBeInTheDocument();
  });

  it("stays hidden when the store list cannot load", async () => {
    setCurrentIdentity(ACCOUNTANT);
    mockFetch({
      "GET /api/v2/auth/my-stores": { status: 500, body: { detail: "boom" } },
      "GET /api/v2/maintenance-status": { body: { enabled: false, message: "" } },
      "GET /api/v2/*": { body: {} },
    });
    renderShell();
    await screen.findByText("page");
    expect(screen.queryByTitle("Switch store")).not.toBeInTheDocument();
  });

  it("hides the chip from a store admin who works at one store", async () => {
    // TEST_ADMIN is signed in by default: an admin, not an accountant.
    // An admin may work at more than one store (Store members), so
    // the shell asks; one store means nothing to switch to.
    const calls = mockFetch({
      "GET /api/v2/maintenance-status": { body: { enabled: false, message: "" } },
      "GET /api/v2/auth/my-stores": { body: { stores: [ALPHA] } },
      "GET /api/v2/*": { body: {} },
    });
    renderShell();
    await screen.findByText("page");
    await waitFor(() =>
      expect(callsTo(calls, "GET /api/v2/auth/my-stores")).toHaveLength(1));
    expect(screen.queryByTitle("Switch store")).not.toBeInTheDocument();
  });

  it("shows a store admin the chip once they work at two stores", async () => {
    mockFetch({
      "GET /api/v2/maintenance-status": { body: { enabled: false, message: "" } },
      "GET /api/v2/auth/my-stores": { body: { stores: [ALPHA, BETA] } },
      "GET /api/v2/*": { body: {} },
    });
    renderShell();
    expect(await screen.findByTitle("Switch store")).toBeInTheDocument();
  });
});

describe("accountant switch popup", () => {
  it("switches to the other store and lands on Reports", async () => {
    setCurrentIdentity(ACCOUNTANT);
    const calls = mockFetch({
      "GET /api/v2/auth/my-stores": { body: { stores: [ALPHA, BETA] } },
      "POST /api/v2/auth/switch-store": { body: SWITCHED_TO_BETA },
    });
    const onClose = renderModal();
    await screen.findByText("Beta Books");
    // Nobody adds a store from the popup.
    expect(screen.queryByRole("button", { name: /add/i })).not.toBeInTheDocument();
    // The current store cannot be picked again.
    expect(screen.getByRole("button", { name: /^Alpha Books/ })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: /^Beta Books/ }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(callsTo(calls, "POST /api/v2/auth/switch-store")[0].body)
      .toEqual({ store_id: 2 });
    expect(await screen.findByTestId("where")).toHaveTextContent("/reports");
    // The identity is the store-B login now…
    expect(getCurrentIdentity()).toMatchObject({
      user_id: 42, store_id: 2, role: "accountant",
    });
    // …the PWA fallback follows the session's new refresh row, and
    // nothing is remembered for a re-entry after refresh.
    expect(getRefreshFallback()).toBe("beta-row");
    expect(window.localStorage.getItem("db.owner_active_store")).toBeNull();
  });

  it("shows why when the server refuses the switch", async () => {
    setCurrentIdentity(ACCOUNTANT);
    mockFetch({
      "GET /api/v2/auth/my-stores": { body: { stores: [ALPHA, BETA] } },
      "POST /api/v2/auth/switch-store": { status: 404, body: { detail: "Store not found" } },
    });
    const onClose = renderModal();
    await userEvent.click(await screen.findByRole("button", { name: /^Beta Books/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Store not found");
    expect(onClose).not.toHaveBeenCalled();
    expect(getCurrentIdentity()).toMatchObject({ user_id: 41, store_id: 1 });
    // Still able to pick again: nothing is left busy.
    expect(screen.getByRole("button", { name: /^Beta Books/ })).toBeEnabled();
  });

  it("offers a retry when the store list cannot load", async () => {
    setCurrentIdentity(ACCOUNTANT);
    mockFetch({
      "GET /api/v2/auth/my-stores": { status: 500, body: { detail: "boom" } },
    });
    renderModal();
    expect(await screen.findByText("Could not load your stores.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /retry/i })).toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    setCurrentIdentity(ACCOUNTANT);
    mockFetch({
      "GET /api/v2/auth/my-stores": { body: { stores: [ALPHA, BETA] } },
    });
    renderModal();
    await screen.findByText("Beta Books");
    expect(screen.getByText("actual")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Buscar tiendas por nombre o dirección…"))
      .toBeInTheDocument();
    expect(englishLeftovers(document.body, ["switchStore.", "shell.switchStore"]))
      .toEqual([]);
  });
});

describe("store member switch popup", () => {
  const MEMBER = { ...TEST_ADMIN, user_id: 7, role: "admin", store_id: 1 };

  it("switches with no add-store control and remembers the store for refresh", async () => {
    setCurrentIdentity(MEMBER);
    mockFetch({
      "GET /api/v2/auth/my-stores": { body: { stores: [
        { ...ALPHA, is_home: true }, BETA,
      ] } },
      "POST /api/v2/auth/switch-store": { body: {
        ...SWITCHED_TO_BETA, role: "admin", user_id: 7, refresh_jti: null,
        // An Admin holds both dashboard boxes; /dashboard needs one.
        permissions: ["dashboard.read", "dashboard_overview.read"],
      } },
    });
    renderModal();
    await screen.findByText("Beta Books");
    expect(screen.queryByRole("button", { name: /add/i })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Beta Books/ }));
    await waitFor(() =>
      expect(screen.getByTestId("where")).toHaveTextContent("/dashboard"));
    expect(window.localStorage.getItem("db.owner_active_store")).toBe("2");
    expect(getCurrentIdentity()).toMatchObject({ user_id: 7, store_id: 2, role: "admin" });
  });

  it("lists the stores with a star and the current marker", async () => {
    setCurrentIdentity(MEMBER);
    mockFetch({
      "GET /api/v2/auth/my-stores": { body: { stores: [ALPHA, BETA] } },
    });
    renderModal();
    const row = (await screen.findByText("Alpha Books")).closest("div")!;
    expect(within(row.parentElement!).getByText("current")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Favorite Beta Books" })).toBeInTheDocument();
  });
});

describe("switch popup: search and favourites", () => {
  const MEMBER = { ...TEST_ADMIN, user_id: 7, role: "admin", store_id: 1 };
  const SEARCH = "Search stores by name or address…";

  it("searches by name or address and says when nothing matches", async () => {
    setCurrentIdentity(MEMBER);
    mockFetch({ "GET /api/v2/auth/my-stores": { body: { stores: [ALPHA, BETA] } } });
    renderModal();
    await screen.findByText("Beta Books");
    await userEvent.type(screen.getByPlaceholderText(SEARCH), "oak");
    expect(screen.queryByText("Alpha Books")).toBeNull();
    expect(screen.getByText("Beta Books")).toBeInTheDocument();
    await userEvent.clear(screen.getByPlaceholderText(SEARCH));
    await userEvent.type(screen.getByPlaceholderText(SEARCH), "zzz");
    expect(screen.getByText("No stores match")).toBeInTheDocument();
  });

  it("the favourites tab is empty until a store is starred", async () => {
    window.localStorage.removeItem("db.store_favorites");
    setCurrentIdentity(MEMBER);
    mockFetch({ "GET /api/v2/auth/my-stores": { body: { stores: [ALPHA, BETA] } } });
    renderModal();
    await screen.findByText("Beta Books");
    await userEvent.click(screen.getByRole("button", { name: "★ Favorites (0)" }));
    expect(screen.getByText("No favorites yet")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "All stores (2)" }));
    await userEvent.click(screen.getByRole("button", { name: "Favorite Beta Books" }));
    expect(screen.getByRole("button", { name: "Unfavorite Beta Books" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "★ Favorites (1)" })).toBeInTheDocument();
    window.localStorage.removeItem("db.store_favorites");
  });
});
