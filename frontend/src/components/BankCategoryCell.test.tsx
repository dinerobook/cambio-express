import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

import { BankCategoryCell, type CategoryCellRow } from "./BankCategoryCell";
import { ToastProvider } from "./ui";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";

// A bank row tagged with a daily book kind but with no line of its
// own is "not booked" and offers "Pick a day". A row MATCHED to an
// entry the cashier typed is on the books already: it must say
// neither (it once said both, BankSync INVARIANTS "Matching").

const GROUPS = [{
  label: "Daily book", posts_to_daily: true,
  options: [{ slug: "check_deposit", label: "Check deposit" }],
}];

const BASE: CategoryCellRow = {
  id: 3, category_slug: "check_deposit", booked_on: "",
  report_date_override: "", bank_date: "2026-11-09",
};

function renderCell(row: CategoryCellRow) {
  return render(
    <MemoryRouter>
      <ToastProvider>
        <BankCategoryCell
          row={row} groups={GROUPS}
          labels={new Map([["check_deposit", "Check deposit"]])}
          bookable={new Set(["check_deposit"])}
          onChanged={vi.fn()} onMakeRule={vi.fn()}
        />
      </ToastProvider>
    </MemoryRouter>,
  );
}

describe("BankCategoryCell", () => {
  it("says not booked and offers a day for a tagged row with no line", () => {
    setCurrentIdentity(TEST_ADMIN);
    renderCell({ ...BASE, books_status: "not_on_books" });
    expect(screen.getByText("not booked")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pick a day" })).toBeInTheDocument();
  });

  it("says neither for a row matched to a typed entry", () => {
    setCurrentIdentity(TEST_ADMIN);
    renderCell({ ...BASE, books_status: "matched" });
    expect(screen.queryByText("not booked")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pick a day" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Change day" })).not.toBeInTheDocument();
  });

  it("keeps the old behaviour when the list sends no status", () => {
    setCurrentIdentity(TEST_ADMIN);
    renderCell(BASE);
    expect(screen.getByText("not booked")).toBeInTheDocument();
  });

  it("is read only without bank edit", () => {
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["bank_sync.read"] });
    renderCell({ ...BASE, books_status: "matched" });
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.getByText("Check deposit")).toBeInTheDocument();
  });
});
