import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { BillingTabs, StoresTabs } from "./SuperadminTabs";
import { signInAs } from "../test/renderRoute";

// A platform page's parts are route tabs (owner, 2026-12-01: one
// structure everywhere); a tab the person may not open hides itself.

function at(path: string, node: React.ReactNode) {
  return render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>);
}

describe("platform page tabs", () => {
  it("shows Stores and Billing with their parts as tabs", () => {
    signInAs({ role: "superadmin", store_id: null, permissions: [] });
    at("/superadmin/setup-progress", <StoresTabs />);
    expect(screen.getByRole("tab", { name: "All stores" })).toHaveAttribute("href", "/superadmin/stores");
    expect(screen.getByRole("tab", { name: "Setup progress" })).toHaveAttribute("href", "/superadmin/setup-progress");
    at("/superadmin/billing", <BillingTabs />);
    expect(screen.getByRole("tab", { name: "Overview" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Discounts" })).toBeInTheDocument();
  });

  it("hides a tab the staff login may not open", () => {
    signInAs({ role: "staff", store_id: null, permissions: ["sa_stores.read", "sa_billing.read"] });
    at("/superadmin/stores", <><StoresTabs /><BillingTabs /></>);
    expect(screen.getByRole("tab", { name: "All stores" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Setup progress" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Discounts" })).not.toBeInTheDocument();
  });
});
