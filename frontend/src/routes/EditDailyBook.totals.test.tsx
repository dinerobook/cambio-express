import { describe, it, expect } from "vitest";

import { computeTotals, countedOverShort, type FormState } from "./editDailyBook.totals";
import type { DailyReportRow } from "../api/dailybook";

// Regression test for the daily-book totals: `safe_balance` must NOT be
// counted as a disbursement. The server's DailyReport.total_disbursements
// excludes it (safe balance is retained cash that becomes the next day's
// opening forward_balance), so counting it here overstated "Out" and made
// the editor disagree with the calendar/period views.

function makeForm(over: Partial<FormState> = {}): FormState {
  return {
    taxable_sales: 0, non_taxable: 0, sales_tax: 0,
    bill_payment_charge: 0, phone_recargas: 0, boost_mobile: 0,
    money_order_fees: 0,
    check_cashing_fees: 0, return_check_hold_fees: 0,
    forward_balance: 0,
  forward_balance_override: null, rebates_commissions: 0,
    cash_deposit: 0, safe_balance: 0,
    notes: "",
    ...over,
  };
}

function makeReport(over: Partial<DailyReportRow> = {}): DailyReportRow {
  // Only the report-derived fields computeTotals reads matter here; the
  // rest can be zero-filled.
  return {
    money_transfer: 0, money_order: 0, from_bank: 0, other_cash_in: 0,
    payroll_expense: 0, payroll_check: 0,
    return_check_paid_back: 0,
    cash_purchases: 0, cash_expense: 0, check_purchases: 0,
    check_expense: 0, outside_cash_drops: 0, checks_deposit: 0,
    other_cash_out: 0,
    ...over,
  } as DailyReportRow;
}

describe("computeTotals", () => {
  it("excludes safe_balance from disbursements", () => {
    const form = makeForm({
      cash_deposit: 100,
      safe_balance: 2000, // retained cash — must not count as Out
    });
    const { disbursements } = computeTotals(
      form, makeReport({ payroll_expense: 50 }),
    );
    // cash_deposit + report payroll — NOT safe_balance.
    expect(disbursements).toBe(150);
  });

  it("keeps other editable + derived disbursements", () => {
    const form = makeForm({ cash_deposit: 100 });
    const report = makeReport({
      payroll_expense: 50, cash_purchases: 30, outside_cash_drops: 20,
    });
    const { disbursements } = computeTotals(form, report);
    expect(disbursements).toBe(200); // 100 + 50 + 30 + 20
  });

  it("net is receipts minus disbursements (over_short is NOT folded in)", () => {
    const form = makeForm({
      taxable_sales: 500,
      cash_deposit: 100,
      safe_balance: 999, // still excluded from Out
    });
    const { receipts, disbursements, net } = computeTotals(form, makeReport());
    expect(receipts).toBe(500);
    expect(disbursements).toBe(100);
    expect(net).toBe(400); // 500 - 100 — matches the server's net
  });

  it("overShort is the cash reconciliation: out + safe - in, checks excluded", () => {
    // Balanced day: opened with 1000, kept 1000 in the safe, nothing
    // else → over_short 0.
    const balanced = computeTotals(
      makeForm({ forward_balance: 1000, safe_balance: 1000 }),
      makeReport(),
    );
    expect(balanced.overShort).toBe(0);

    // Check purchases/expenses are non-cash → they must cancel out of
    // the reconciliation (they're in disbursements, backed out here).
    const withChecks = computeTotals(
      makeForm({ forward_balance: 1000, safe_balance: 1000 }),
      makeReport({ check_purchases: 250, check_expense: 75 }),
    );
    expect(withChecks.overShort).toBe(0);

    // Opened with 1000, kept nothing, paid nothing → the books say
    // 1000 vanished: SHORT (negative).
    const short = computeTotals(
      makeForm({ forward_balance: 1000, safe_balance: 0 }),
      makeReport(),
    );
    expect(short.overShort).toBe(-1000);
  });
});


describe("money_order as a derived receipt", () => {
  it("reads money_order off the report row, not the form", () => {
    const { receipts } = computeTotals(
      makeForm(),
      makeReport({ money_order: 125 }),
    );
    expect(receipts).toBe(125);
  });
});


describe("held checks", () => {
  // Same check, two ways: deposited the same day, or held. The Out
  // total and over/short must agree; the later deposit of a held
  // check moves neither.
  it("counts checks held in Out and over/short like a check deposit", () => {
    const form = makeForm({ forward_balance: 5000, safe_balance: 1000 });
    const sameDay = computeTotals(form, makeReport({ checks_deposit: 4000 }));
    const held = computeTotals(form, makeReport({ checks_held: 4000 }));
    expect(held.disbursements).toBe(4000);
    expect(held.disbursements).toBe(sameDay.disbursements);
    expect(held.overShort).toBe(sameDay.overShort);
    expect(held.overShort).toBe(0);
  });

  it("leaves a held-check deposit out of every total", () => {
    const form = makeForm({ forward_balance: 1000, safe_balance: 1000 });
    const plain = computeTotals(form, makeReport());
    const depositDay = computeTotals(
      form, makeReport({ held_checks_deposited: 4000 }),
    );
    expect(depositDay).toEqual(plain);
  });
});

describe("countedOverShort: the whole drawer is not a loss", () => {
  const says = (form: Partial<FormState>, report: Partial<DailyReportRow> = {}) => {
    const f = makeForm(form);
    const r = makeReport(report);
    return countedOverShort(computeTotals(f, r), f, r);
  };

  it("says not counted while the safe is empty and money is missing", () => {
    expect(says({ forward_balance: 1000, taxable_sales: 500 }).counted).toBe(false);
  });

  it("is a figure as soon as the safe balance is typed", () => {
    expect(says({ forward_balance: 1000, taxable_sales: 500, safe_balance: 100 }))
      .toEqual({ value: -1400, counted: true, countedWith: [] });
  });

  it("is a figure when everything went to the bank", () => {
    expect(says({ taxable_sales: 900, cash_deposit: 895 }).counted).toBe(true);
  });

  it("is no figure while the opening cash was left out beside a deposit", () => {
    expect(says({ forward_balance: 1000, taxable_sales: 20000, cash_deposit: 20000 }).counted)
      .toBe(false);
  });

  it("picks between two readings the way the server does", () => {
    const report = {
      forward_balance: 2390, forward_balance_carry: 2390,
      over_short: -2490, over_short_counted: null, over_short_brought: [0, -3000],
    };
    const form = { forward_balance: 2390, taxable_sales: 100 };
    expect(says({ ...form, safe_balance: 5390 }, report).value).toBe(-100);
    expect(says({ ...form, safe_balance: 2480 }, report).value).toBe(-10);
    expect(says({ ...form, safe_balance: 2495 }, report).value).toBe(5);
    expect(says({ ...form, safe_balance: 3000 }, report).value).toBe(0);
  });

  it("starts afresh from an opening cash typed just now", () => {
    const report = {
      forward_balance: 1195, forward_balance_carry: 1195, over_short: -1195, over_short_counted: null,
      counted_with: ["2026-10-02"], over_short_brought: [-700],
    };
    const typed = { forward_balance: 400, taxable_sales: 100, safe_balance: 501 };
    expect(says(typed, report)).toMatchObject({ value: 1, countedWith: [] });
    expect(says({ ...typed, forward_balance: 1195 }, report).countedWith).toEqual(["2026-10-02"]);
    // Put right by a few dollars, the day before is still in it.
    expect(says({ forward_balance: 1200, taxable_sales: 100, safe_balance: 1990 }, {
      ...report, over_short_brought: [-695],
    })).toMatchObject({ value: 0, countedWith: ["2026-10-02"] });
  });

  it("sees the opening cash and the safe both changed by the same amount", () => {
    expect(says({ forward_balance: 1300, taxable_sales: 100, safe_balance: 1600 }, {
      forward_balance: 1000, forward_balance_carry: 1000, over_short: 200, over_short_counted: -300,
      counted_with: ["2026-10-02"], over_short_brought: [-500],
    }).value).toBe(0);
  });

  it("covers the days before again once the opening cash is released", () => {
    expect(says({ forward_balance: 1195, taxable_sales: 100, safe_balance: 1791 }, {
      forward_balance: 1690, forward_balance_carry: 1195, over_short: 1, over_short_counted: 1,
      counted_with: [], over_short_brought: [-5],
    }).value).toBe(-4);
  });

  it("keeps the server's answer for a day nothing was changed on", () => {
    const form = { forward_balance: 1000, cash_deposit: 800 };
    expect(says(form, { over_short: -200, over_short_counted: -200 }).counted).toBe(true);
    expect(says(form, { over_short: -200, over_short_counted: null }).counted).toBe(false);
  });

  it("covers the earlier days nobody counted, also while typing", () => {
    const report = {
      over_short: 4998, over_short_counted: -2, counted_with: ["2026-10-02"],
      over_short_brought: [-5000],
    };
    const form = { forward_balance: 1000, taxable_sales: 300 };
    expect(says({ ...form, safe_balance: 6298 }, report))
      .toEqual({ value: -2, counted: true, countedWith: ["2026-10-02"] });
    expect(says({ ...form, safe_balance: 6300 }, report).value).toBe(0);
    // Before the first save of the count too.
    expect(says({ ...form, safe_balance: 6298 }, {
      ...report, over_short: -1300, over_short_counted: null,
    }).value).toBe(-2);
  });
});
