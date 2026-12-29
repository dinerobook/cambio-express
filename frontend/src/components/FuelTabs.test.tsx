import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { FuelTabs } from "./FuelTabs";
import { renderRoute, signInAs } from "../test/renderRoute";

// A tab is there for whoever may open it, by the boxes of their role
// (owner, 2026-12-28), and nothing says it is missing.
describe("Fuel tabs", () => {
  it.each([
    [["fuel.read"], ["Daily", "Grades"]],
    [["fuel_invoices.read"], ["Invoices", "Payments"]],
    [["fuel_setup.update"], ["Grades"]],
    [["fuel_setup.delete"], ["Grades"]],
    [["fuel.read", "fuel_invoices.read"], ["Daily", "Invoices", "Payments", "Grades"]],
    [["day_close.read", "day_close.update"], []],
  ])("%j sees %j", (permissions, tabs) => {
    signInAs({ role: "employee", permissions });
    renderRoute(<FuelTabs />, { path: "/fuel" });
    expect(screen.queryAllByRole("tab").map((a) => a.textContent)).toEqual(tabs);
  });
});
