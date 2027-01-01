import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

import { BankCategoryCell, type CategoryCellRow } from "./BankCategoryCell";
import { ToastProvider } from "./ui";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";

// A bank row tagged with a daily book kind but with no line of its
// own is "not booked" and offers "Pick a day". A row MATCHED to an
// entry the cashier typed is on the books already: it must say
// neither (it once said both, BankSync INVARIANTS "Matching").

const api = { categorizeTransaction: vi.fn(), uncategorizeTransaction: vi.fn() };
const features = vi.fn<() => string[]>();
vi.mock("../api/bankSync", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/bankSync")>()),
  categorizeTransaction: (...a: unknown[]) => api.categorizeTransaction(...a),
  uncategorizeTransaction: (...a: unknown[]) => api.uncategorizeTransaction(...a),
}));
vi.mock("../api/account", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/account")>()),
  useSessionStatus: () => ({ data: { features: features() } }),
}));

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
    <QueryClientProvider client={new QueryClient()}>
    <MemoryRouter>
      <ToastProvider>
        <BankCategoryCell
          row={row} groups={GROUPS}
          labels={new Map([["check_deposit", "Check deposit"]])}
          bookable={new Set(["check_deposit"])}
          onChanged={vi.fn()} onMakeRule={vi.fn()}
        />
      </ToastProvider>
    </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  features.mockReturnValue(["module_price_book"]);
  Object.values(api).forEach((f) => f.mockReset().mockResolvedValue({ transaction: {} }));
});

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

  it("offers a rule, but not for what only a vendor's invoice gives", () => {
    setCurrentIdentity(TEST_ADMIN);
    const { unmount } = renderCell(BASE);
    expect(screen.getByRole("button", { name: "Make a rule" })).toBeInTheDocument();
    unmount();
    renderCell({ ...BASE, category_slug: "vendor_invoice" });
    expect(screen.queryByRole("button", { name: "Make a rule" })).not.toBeInTheDocument();
  });

  describe("a row that paid a vendor's invoice", () => {
    const PAID = {
      ...BASE, category_slug: "vendor_invoice",
      vendor_payment: { invoices: [{ id: 1 }, { id: 2 }] },
    } as unknown as CategoryCellRow;
    const without = (box: string) => setCurrentIdentity({
      ...TEST_ADMIN, permissions: TEST_ADMIN.permissions.filter((p) => p !== box),
    });

    it.each([
      ["another category", "check_deposit", "Saved. The invoices are as they were before."],
      ["Uncategorized", "", "Undone. The invoices are as they were before, and the bank transaction is in Needs you."],
    ])("%s takes it off, and says what became of the invoices", async (_what, slug, said) => {
      setCurrentIdentity(TEST_ADMIN);
      renderCell(PAID);
      await userEvent.selectOptions(screen.getByRole("combobox"), slug);
      expect(await screen.findByText(said)).toBeInTheDocument();
    });

    it("another row says nothing of an invoice", async () => {
      setCurrentIdentity(TEST_ADMIN);
      renderCell(BASE);
      await userEvent.selectOptions(screen.getByRole("combobox"), "");
      expect(api.uncategorizeTransaction).toHaveBeenCalled();
      expect(screen.queryByText(/as (it was|they were) before/)).not.toBeInTheDocument();
    });

    it("is read only for who may not change Purchases, while it is on", () => {
      without("purchases.update");
      const { unmount } = renderCell(PAID);
      expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
      unmount();
      // Any other row stays theirs to answer, and this one too once
      // Purchases is off.
      const other = renderCell(BASE);
      expect(screen.getByRole("combobox")).toBeInTheDocument();
      other.unmount();
      features.mockReturnValue([]);
      renderCell(PAID);
      expect(screen.getByRole("combobox")).toBeInTheDocument();
    });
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
