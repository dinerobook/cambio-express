import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import Settings from "./Settings";
import { setLanguage } from "../i18n";

// The reported bug: an employee saw a Billing tab whose content
// hid itself. Tabs now come from the route table, so the set of
// tabs IS the set of pages the person can open.
//
// One page, two sets of tabs (owner, 2026-12-03): Account → Settings is
// the person's own (Profile, Security); Setup → Store settings is the
// store's (General, Money services, Billing, Referrals). The URL picks.

const features = { current: ["module_money_services"] as string[] };

vi.mock("../api/account", () => ({
  useProfile: () => ({ data: undefined, isLoading: true }),
  useStoreInfo: () => ({ data: undefined }),
  useSessionStatus: () => ({ data: { features: features.current } }),
  changePassword: vi.fn(),
  updateProfile: vi.fn(), updateStoreInfo: vi.fn(),
}));

function signIn(role: string, permissions: string[]) {
  window.localStorage.setItem("db.identity", JSON.stringify({
    user_id: 1, username: "u", full_name: "U", role, store_id: 7, permissions,
  }));
}

function tabs(): string[] {
  return screen.getAllByRole("tab").map((el) => el.textContent ?? "");
}

function renderAt(path: string) {
  return render(<MemoryRouter initialEntries={[path]}><Settings /></MemoryRouter>);
}

describe("<Settings>: the person's own tabs", () => {
  beforeEach(() => window.localStorage.clear());

  it("Settings holds only Profile and Security, for every role", () => {
    for (const [role, perms] of [
      ["employee", ["transfers.read"]],
      ["admin", ["settings.read", "settings.update"]],
      ["superadmin", []],
    ] as const) {
      signIn(role, [...perms]);
      const { unmount } = render(
        <MemoryRouter initialEntries={["/settings/profile"]}><Settings /></MemoryRouter>,
      );
      expect(screen.getByRole("heading", { name: "Settings" })).toBeInTheDocument();
      expect(tabs()).toEqual(["Profile", "Security"]);
      unmount();
    }
  });
});

describe("<Settings>: the store's tabs follow route access", () => {
  beforeEach(() => window.localStorage.clear());

  it("is titled Store settings", () => {
    signIn("admin", ["settings.read", "settings.update"]);
    renderAt("/settings/general");
    expect(screen.getByRole("heading", { name: "Store settings" })).toBeInTheDocument();
  });

  it("an employee granted settings.read gets General only: Money services is its own box", () => {
    signIn("employee", ["settings.read"]);
    renderAt("/settings/general");
    expect(tabs()).toEqual(["General"]);
  });

  it("the Money services box alone opens the Money services tab", () => {
    signIn("employee", ["money_services.read"]);
    renderAt("/settings/money-services");
    expect(tabs()).toEqual(["Money services"]);
  });

  it("no Money services tab where the store has no Money services", () => {
    features.current = [];
    signIn("admin", ["settings.read", "money_services.read", "billing.update"]);
    renderAt("/settings/general");
    expect(tabs()).toEqual(["General", "Billing", "Referrals"]);
    features.current = ["module_money_services"];
  });

  it("a store admin gets every store tab", () => {
    signIn("admin", ["settings.read", "settings.update", "money_services.read", "billing.update"]);
    renderAt("/settings/billing");
    expect(tabs()).toEqual(["General", "Money services", "Billing", "Referrals"]);
  });

  it("Billing and Referrals follow the Billing box, not the role", () => {
    // Its own box (owner, 2026-12-02): an admin without it has none,
    // an employee given it has both.
    signIn("admin", ["settings.read", "settings.update"]);
    const { unmount } = renderAt("/settings/general");
    expect(tabs()).toEqual(["General"]);
    unmount();
    signIn("employee", ["settings.read", "billing.update"]);
    renderAt("/settings/general");
    expect(tabs()).toEqual(["General", "Billing", "Referrals"]);
  });
});

describe("<Settings> tabs in Spanish", () => {
  beforeEach(() => window.localStorage.clear());

  it("a store admin's store tabs read in Spanish", () => {
    setLanguage("es");
    signIn("admin", ["settings.read", "settings.update", "money_services.read", "billing.update"]);
    renderAt("/settings/general");
    expect(screen.getByRole("heading", { name: "Configuración de la tienda" })).toBeInTheDocument();
    expect(tabs()).toEqual(["General", "Servicios de dinero", "Facturación", "Referidos"]);
  });
});
