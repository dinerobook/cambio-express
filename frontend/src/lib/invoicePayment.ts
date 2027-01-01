import { useSessionStatus } from "../api/account";
import type { InvoiceRow } from "../api/catalog";
import { t } from "../i18n";

// How a vendor was paid, as it is typed (components/PaymentFields) and
// as the server is told.

/** "" = paid before anybody was asked how. */
export type PaidHow = "" | "open" | "cash" | "check" | "bank";

export interface Payment {
  how: PaidHow;
  checkNumber: string;
  /** The register's cash: that money is on the Daily book's Cash
   *  purchases, and the Retail P&L reads it there, once. */
  fromRegister: boolean;
  paidOn: string;
}

/** What the server is told about a payment. "" is left as it is. */
export function paymentBody(p: Payment, hasDailyBook: boolean) {
  const paid = p.how !== "open";
  return {
    status: paid ? "paid" : "open",
    paid_how: p.how === "open" || p.how === "" ? null : p.how,
    paid_on: paid && p.paidOn ? p.paidOn : null,
    check_number: p.how === "check" ? p.checkNumber.trim() : "",
    paid_from_register: hasDailyBook && p.how === "cash" && p.fromRegister,
  };
}

/** Only a store with the Daily book has the register's cash in it. */
export function useHasDailyBook(): boolean {
  const features = useSessionStatus().data?.features;
  return features === undefined || features.includes("module_day_close");
}

/** What is read of an invoice here; the bank side sends no more. */
type PaidInvoice = Pick<InvoiceRow, "status" | "total" | "check_number"> & {
  paid_how: string;
} & Partial<Pick<InvoiceRow, "paper_total" | "verified_at">>;

/** Saved before its costs were typed: what is owed is not known yet. */
const hasNoTotal = (inv: PaidInvoice) =>
  inv.total === 0 && inv.paper_total == null && inv.verified_at == null;

/** "Not paid yet", "Check 1042". Before they were asked: "Paid". Free
 *  goods only: there is nothing to pay. */
export function paidWord(inv: PaidInvoice): string {
  if (inv.status !== "paid") {
    return t(inv.total !== 0 ? "inv.notPaidYet"
      : hasNoTotal(inv) ? "inv.noTotalYet" : "inv.nothingToPay");
  }
  if (inv.paid_how === "check") {
    return inv.check_number ? t("inv.checkNumbered", { number: inv.check_number }) : t("inv.check");
  }
  return t(inv.paid_how === "cash" ? "inv.cash"
    : inv.paid_how === "bank" ? "inv.bank" : "inv.paid");
}

export const isOwed = (inv: InvoiceRow) =>
  inv.status !== "paid" && (inv.total !== 0 || hasNoTotal(inv));
