import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { RecentReceipts } from "../components/RegisterActivity";
import { setDisplayTimezone } from "../lib/datetime";
import { mockFetch } from "../test/fetchMock";
import { renderRoute } from "../test/renderRoute";
import TransactionDetail from "./TransactionDetail";
import TransactionItems from "./TransactionItems";
import Transactions from "./Transactions";

// A register time shows as the register wrote it (owner, 2026-12-29),
// in a store with any timezone or none, on a computer anywhere: a sale
// at 11:02 PM read 5:02 PM in a Texas store with no timezone saved.
// Every case: api/Modules/PosImport/SCENARIOS.md.

const AT = "2026-12-28T23:02:15";
const sale = {
  id: 9, business_date: "2026-12-28", reporting_date: "2026-12-28",
  source_file: "PJR-9.xml", kind: "sale", register_id: "1", cashier_id: "3",
  cashier_name: "Noel", detail_type: "", till_id: "7", transaction_no: "T-1001",
  event_sequence_id: "1", started_at: "2026-12-28T23:01:40", ended_at: AT,
  receipt_at: AT, outside: false, training_mode: false, offline: false,
  suspended: false, gross: 3, net: 3, tax: 0, grand_total: 3, item_count: 1,
  has_voided_line: false, superseded: false, superseded_by_id: null,
  linked_reason: "", linked_transaction_no: "", linked_id: null,
  prepay_voided: false, loyalty_program: "", lines: [], tenders: [],
};
const line = {
  id: 1, transaction_id: 9, transaction_no: "T-1001", business_date: "2026-12-28",
  reporting_date: "2026-12-28", at: AT, kind: "sale", register_id: "1",
  cashier_id: "3", cashier_name: "Noel", status: "normal", pos_code: "0490",
  description: "COLA", merchandise_code: "1", department_name: "Drinks",
  quantity: 1, amount: 3, unit_price: 3, regular_price: 3, below_regular: false,
  is_fuel: false, gallons: 0, cost: null, margin_pct: null,
};
const tile = {
  id: 9, transaction_no: "T-1001", cashier_id: "3", cashier_name: "Noel",
  kind: "sale", register_id: "1", total: 3, has_voided_line: false,
  ended_at: AT, business_date: "2026-12-28",
};

function serve() {
  mockFetch({
    "GET /api/v2/posimport/transactions": { body: {
      rows: [sale], total: 1, page: 1, total_pages: 1, total_grand: 3, voided_count: 0,
      kind_counts: { all: 1, sale: 1, refund: 0, void: 0, voided_items: 0, no_sale: 0 },
    } },
    "GET /api/v2/posimport/transactions/9": { body: { transaction: sale } },
    "GET /api/v2/posimport/transaction-lines": { body: {
      rows: [line], total: 1, page: 1, total_pages: 1, total_quantity: 1,
      total_gallons: 0, total_amount: 3, total_cost: 0, costed_amount: 0, departments: [],
    } },
  });
}

afterEach(() => {
  setDisplayTimezone(null);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

// "" is a store with none saved: the page then reads the device's zone.
const ZONES = ["", "America/Chicago", "America/New_York", "Asia/Karachi", "Pacific/Honolulu"];

describe("a register time", () => {
  it.each(ZONES)("shows what the register wrote on every page", async (zone) => {
    setDisplayTimezone(zone);
    serve();
    const pages = [
      { page: <Transactions />, times: { "Dec 28, 2026, 23:02": 1 } },
      { page: <TransactionItems />, times: { "Dec 28, 2026, 23:02": 1 } },
      { page: <RecentReceipts receipts={[tile]} />, times: { "Dec 28, 2026, 23:02": 1 } },
      {
        // Under the page's title and beside "Ended"; "Started"; the receipt.
        page: <TransactionDetail />, path: "/transactions/:id", at: "/transactions/9",
        times: {
          "Dec 28, 2026, 23:02": 2, "Dec 28, 2026, 23:01": 1,
          "Mon, Dec 28, 2026 · 11:02 PM": 1,
        },
      },
    ];
    for (const { page, times, ...where } of pages) {
      renderRoute(page, where);
      for (const [time, shown] of Object.entries(times)) {
        // The whole text: no zone is named after it, for the register
        // wrote none.
        expect(await screen.findAllByText(time)).toHaveLength(shown);
      }
      cleanup();
    }
  });

  it("writes the register's own time in the CSV", async () => {
    for (const zone of ZONES) {
      for (const page of [<Transactions key="t" />, <TransactionItems key="i" />]) {
        setDisplayTimezone(zone);
        serve();
        let blob: Blob | null = null;
        vi.spyOn(URL, "createObjectURL").mockImplementation((b) => { blob = b as Blob; return "blob:x"; });
        vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
        renderRoute(page);
        await screen.findByText("T-1001");
        await userEvent.click(screen.getByRole("button", { name: /Export CSV/i }));
        await waitFor(() => expect(blob).not.toBeNull());
        expect(await blob!.text()).toContain("2026-12-28 23:02,");
        cleanup();
      }
    }
  });
});
