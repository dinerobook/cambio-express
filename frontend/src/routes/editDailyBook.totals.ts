// Pure helpers extracted from EditDailyBook.tsx so the route file can
// export only its component (the `react-refresh/only-export-components`
// lint rule). `computeTotals` is unit-tested in
// EditDailyBook.totals.test.tsx.
import type { DailyReportRow } from "../api/dailybook";

export interface FormState {
  taxable_sales: number;
  non_taxable: number;
  sales_tax: number;
  bill_payment_charge: number;
  phone_recargas: number;
  boost_mobile: number;
  // NB: no `money_order` — line-item-derived (kind='money_order'),
  // read off the report row like from_bank.
  money_order_fees: number;
  check_cashing_fees: number;
  return_check_hold_fees: number;
  forward_balance: number;
  // null = follow the auto-carry; a number PINS this day's opening
  // cash (M-1). It rides the form so Save can send it, but it never
  // enters the totals — `forward_balance` already holds the number
  // in force, pinned or carried.
  forward_balance_override: number | null;
  rebates_commissions: number;
  cash_deposit: number;
  safe_balance: number;
  // NB: no `payroll_expense` — line-item-derived (payroll_cash kind),
  // read off the report row. `payroll_check` never enters the daily
  // totals at all (monthly P&L only).
  // NB: no `over_short` — it's a derived cash reconciliation, computed
  // here (computeTotals) + server-side, never an editable form field.
  notes: string;
}

export function computeTotals(
  form: FormState | null,
  report: DailyReportRow | null | undefined,
) {
  const receiptsEditable = form ? (
    form.taxable_sales + form.non_taxable + form.sales_tax +
    form.bill_payment_charge + form.phone_recargas + form.boost_mobile +
    form.money_order_fees +
    form.check_cashing_fees + form.return_check_hold_fees +
    form.forward_balance + form.rebates_commissions
  ) : 0;
  // `money_transfer` is Category-3 (derived from the mt_summary
  // per-company breakdown, mirrored onto the report). It is NOT an
  // editable form field — reading it from the report row is what
  // keeps Money In in sync with the saved breakdown instead of an
  // unpersisted input.
  const receiptsDerived =
    (report?.money_transfer ?? 0) + (report?.money_order ?? 0) +
    (report?.from_bank ?? 0) +
    (report?.other_cash_in ?? 0) + (report?.return_check_paid_back ?? 0);
  const receipts = receiptsEditable + receiptsDerived;

  // NOTE: `safe_balance` is deliberately NOT summed here. The server's
  // DailyReport.total_disbursements excludes it (see
  // api/Modules/DailyBook/INVARIANTS.md) because safe balance is cash
  // RETAINED overnight — it becomes the next day's opening
  // `forward_balance` (carry = prior.outside_cash_drops +
  // prior.safe_balance). Counting it as a disbursement here overstated
  // "Out" and understated the day's position, so the editor disagreed
  // with the calendar/period views (which use the server's net).
  const disbursementsEditable = form ? (
    form.cash_deposit
  ) : 0;
  const disbursementsDerived =
    (report?.payroll_expense ?? 0) +
    (report?.cash_purchases ?? 0) + (report?.cash_expense ?? 0) +
    (report?.check_purchases ?? 0) + (report?.check_expense ?? 0) +
    (report?.outside_cash_drops ?? 0) + (report?.checks_deposit ?? 0) +
    (report?.other_cash_out ?? 0) +
    // Checks held count like a same-day check deposit: the cash left
    // the drawer today. `held_checks_deposited` is deliberately NOT
    // here — that cash already left on the day of the hold.
    (report?.checks_held ?? 0);
  const disbursements = disbursementsEditable + disbursementsDerived;

  // Net = the day's cash position, matching the server
  // (`total_receipts - total_disbursements`) and the calendar/period
  // views. Over/Short is a SEPARATE derived reconciliation (below) —
  // it is NOT folded into net.
  const net = receipts - disbursements;

  // Over/Short — the cash-drawer reconciliation. Mirrors the server's
  // DailyReport.computed_over_short (see DailyBook/INVARIANTS.md):
  //   (cash paid out + safe balance) - cash taken in
  // Check purchases/expenses are non-cash so they're excluded; safe
  // balance is cash retained, so it counts as paid out. `disbursements`
  // above already excludes safe_balance and includes the check items,
  // so we back the checks out and add the safe in here. Positive =
  // over (surplus), negative = short (a miscount / data-entry error).
  const checkPurchases = report?.check_purchases ?? 0;
  const checkExpense = report?.check_expense ?? 0;
  const safeBalance = form?.safe_balance ?? 0;
  const overShort =
    disbursements - checkPurchases - checkExpense + safeBalance - receipts;

  return { receipts, disbursements, net, overShort };
}

/** The server's `cash_count.nearest`: one reading, or two (the days
 *  nobody filled in left out, or taken as they stand). `off` is how far
 *  from zero: a 0 between two readings is as far as the nearer one. */
function nearest(readings: number[], inHand: number): { value: number; off: number } {
  // Whole cents, as the server compares them.
  const cents = readings.map((v) => Math.round(v * 100) / 100);
  const leftOut = cents[0], asIs = cents[cents.length - 1];
  if (Math.abs(asIs) <= Math.abs(leftOut)) return { value: asIs, off: Math.abs(asIs) };
  const split = leftOut * asIs < 0 && Math.abs(leftOut) > inHand * 0.01;
  return { value: split ? 0 : leftOut, off: Math.abs(leftOut) };
}

/** What the uncounted days before add to a day, one group per way to
 *  read them (one figure, or pairs). */
function groups(brought: number[]): number[][] {
  if (brought.length < 3) return brought.length ? [brought] : [];
  return brought.flatMap((_, i) => (i % 2 ? [] : [brought.slice(i, i + 2)]));
}

/** The over / short to show, or that the cash is not counted yet.
 *  The server's rule (DailyBook Services/cash_count.py) worked out as
 *  the person types; its own answer stands for a day nothing was
 *  changed on. `countedWith` are earlier days nobody counted, whose
 *  cash is in this count: they move the figure by a fixed amount. */
export function countedOverShort(
  totals: { overShort: number },
  form: FormState | null,
  report: DailyReportRow | null | undefined,
): { value: number; counted: boolean; countedWith: string[] } {
  const own = totals.overShort;
  const saved = report?.over_short_counted;
  const opening = form?.forward_balance ?? 0;
  const moved = report?.forward_balance != null ? opening - report.forward_balance : 0;
  const unchanged = report != null && Math.abs(moved) < 0.005
    && Math.abs((report.over_short ?? 0) - own) < 0.005;
  if (unchanged && saved != null) {
    return { value: saved, counted: true, countedWith: saved === 0 ? [] : report.counted_with ?? [] };
  }
  const putAway = (form?.cash_deposit ?? 0) + (report?.outside_cash_drops ?? 0);
  const counted = unchanged && saved === null
    ? false
    : form == null || form.safe_balance !== 0 || Math.abs(own) < 0.005
      || (putAway > 0 && Math.abs(own) <= putAway * 0.1
        // Else the drawer's own cash is still in it, not typed.
        && (form.forward_balance <= 0 || Math.abs(own) <= form.forward_balance * 0.1));
  if (!counted) return { value: own, counted, countedWith: [] };
  // The days before are read with this one; an opening cash that is not
  // the carry may also start afresh. The one nearer zero is the figure.
  const inHand = (form?.safe_balance ?? 0) + putAway;
  const spans = groups(report?.over_short_brought ?? [])
    .map((g) => nearest(g.map((b) => own + b + moved), inHand));
  const afresh = nearest([own], inHand);
  if (!spans.length || Math.abs(opening - (report?.forward_balance_carry ?? 0)) >= 0.005) {
    spans.push(afresh);
  }
  const best = spans.reduce((a, b) => (b.off < a.off ? b : a));
  return {
    value: best.value, counted,
    countedWith: best === afresh ? [] : report?.counted_with ?? [],
  };
}
