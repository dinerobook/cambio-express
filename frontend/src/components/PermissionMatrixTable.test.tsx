import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { PermissionMatrixTable } from "./PermissionMatrixTable";

// A grouped grid is one card per part of the store (owner,
// 2026-12-04: "MSB ka card alag ho aur retail ka card alag ho aur baki
// sub ka bhi card alag"), each with its own header row and a count of
// the boxes that are on.

const ACTIONS = ["create", "read", "update", "delete"];

describe("PermissionMatrixTable grouped", () => {
  it("puts each part in its own card with its own count", () => {
    const on = new Set(["transfers.read", "transfers.create", "purchases.read"]);
    render(
      <PermissionMatrixTable
        resources={["transfers", "customers", "purchases", "users"]}
        actions={ACTIONS}
        checked={(r, a) => on.has(`${r}.${a}`)}
        onToggle={vi.fn()}
        grouped
      />,
    );
    const msb = screen.getByRole("region", { name: "MSB" });
    expect(within(msb).getByText("Money transfers")).toBeInTheDocument();
    expect(within(msb).queryByText("Purchase invoices")).not.toBeInTheDocument();
    expect(within(msb).getByText("2 of 8 on")).toBeInTheDocument();
    expect(within(msb).getAllByRole("columnheader").length).toBe(5);

    const retail = screen.getByRole("region", { name: "Retail" });
    expect(within(retail).getByText("Purchase invoices")).toBeInTheDocument();
    expect(within(retail).getByText("1 of 4 on")).toBeInTheDocument();

    const store = screen.getByRole("region", { name: "Store" });
    expect(within(store).getByText("0 of 4 on")).toBeInTheDocument();
    // No part with none of its areas on this page.
    expect(screen.queryByRole("region", { name: "Money" })).not.toBeInTheDocument();
  });

  it("stays one plain table when not grouped", () => {
    render(
      <PermissionMatrixTable
        resources={["transfers", "purchases"]}
        actions={ACTIONS}
        checked={() => false}
        onToggle={vi.fn()}
      />,
    );
    expect(screen.queryByRole("region")).not.toBeInTheDocument();
    expect(screen.getAllByRole("table")).toHaveLength(1);
  });
});
