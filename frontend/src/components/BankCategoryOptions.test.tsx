import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { categoryLabels, type BankCategories } from "../api/bankSync";
import { setLanguage } from "../i18n";
import { BankCategoryOptions } from "./BankCategoryOptions";

// The one list behind every bank category picker (GET
// /api/v2/bank/categories). A shop is offered Retail's own names
// (RetailPL CLAUDE.md); what nobody can pick any more keeps its name on
// the rows that carry it.

const SHOP: BankCategories = {
  groups: [
    {
      label: "Retail P&L: expenses", posts_to_daily: false,
      options: [
        { slug: "rec_fuel", label: "Fuel bought" },
        { slug: "rec_4", label: "Rent" },
      ],
    },
    {
      label: "Retail P&L: other income", posts_to_daily: false,
      options: [{ slug: "rec_lottery", label: "Lottery commission" }],
    },
  ],
  past: [{ slug: "rec_9", label: "Old rent" }],
};

function show(current: string) {
  return render(
    <select aria-label="Category" value={current} onChange={() => {}}>
      <option value="">Not categorized</option>
      <BankCategoryOptions
        groups={SHOP.groups} current={current} labels={categoryLabels(SHOP)}
      />
    </select>,
  );
}

const box = () => screen.getByLabelText<HTMLSelectElement>("Category");
const words = () => within(box()).getAllByRole("option").map((o) => o.textContent);

describe("the bank's list of categories", () => {
  afterEach(() => setLanguage("en"));

  it("offers the shop's names in their two groups", () => {
    show("rec_4");
    expect(within(box()).getAllByRole("group").map((g) => g.getAttribute("label")))
      .toEqual(["Retail P&L: expenses", "Retail P&L: other income"]);
    expect(words()).toEqual(["Not categorized", "Fuel bought", "Rent", "Lottery commission"]);
    expect(box().selectedOptions[0]).toHaveTextContent("Rent");
  });

  it("a deleted name is not offered, but a row on it still reads it", () => {
    const other = show("rec_4");
    expect(words()).not.toContain("Old rent");
    other.unmount();
    show("rec_9");
    expect(box()).toHaveValue("rec_9");
    expect(box().selectedOptions[0]).toHaveTextContent("Old rent");
  });

  it("the built-in names and the groups read in Spanish", () => {
    setLanguage("es");
    show("");
    expect(words()).toEqual([
      "Not categorized", "Combustible comprado", "Rent", "Comisión de lotería",
    ]);
    expect(within(box()).getAllByRole("group").map((g) => g.getAttribute("label")))
      .not.toContain("Retail P&L: expenses");
  });
});
