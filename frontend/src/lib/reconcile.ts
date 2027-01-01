import type { BankTransactionRow, VendorPayment } from "../api/bankSync";
import type { PillTone } from "../components/ui";
import { fmtMoney2, fmtNumber } from "./formatters";
import { t, tn, type MessageKey } from "../i18n";

// A bank row's one answer and reason, as the Reconcile page says
// them (BankSync INVARIANTS "One engine"; the server decides them).

export const ANSWER: Record<string, { label: MessageKey; tone: PillTone }> = {
  on_books: { label: "reconcile.answerOnBooks", tone: "accent" },
  ach: { label: "reconcile.answerAch", tone: "accent" },
  pl_line: { label: "reconcile.answerPl", tone: "info" },
  tag: { label: "reconcile.answerTag", tone: "neutral" },
  transfer: { label: "reconcile.answerTransfer", tone: "info" },
  returned_check: { label: "reconcile.answerReturned", tone: "info" },
  vendor_invoice: { label: "reconcile.answerInvoice", tone: "accent" },
  dismissed: { label: "reconcile.answerDismissed", tone: "neutral" },
  void: { label: "reconcile.answerVoid", tone: "neutral" },
  to_review: { label: "reconcile.answerToReview", tone: "warning" },
};

export const REASON: Record<string, MessageKey> = {
  entries_fit: "reconcile.reasonEntriesFit",
  not_on_books: "reconcile.reasonNotOnBooks",
  no_rule: "reconcile.reasonNoRule",
  transfer_alone: "reconcile.reasonTransferAlone",
  returned_check: "reconcile.reasonReturned",
  invoice_changed: "reconcile.reasonInvoiceChanged",
};

/** The row's reason in plain words, "" when it needs nobody. */
export function reasonText(row: BankTransactionRow): string {
  const pull = row.ach_pull;
  if (row.review_reason === "ach_amount_off" && pull) {
    return t("reconcile.reasonAchOff", {
      company: pull.company,
      bank: fmtMoney2(Math.abs(row.amount)),
      book: fmtMoney2(pull.expected_cents / 100),
    });
  }
  const paid = row.vendor_payment;
  if (row.review_reason === "vendor_invoice" && paid) {
    if ((row.vendor_choices ?? 0) > 1) return t("reconcile.reasonInvoices");
    return tn(
      row.amount_cents > 0 ? "reconcile.reasonInvoiceBack" : "reconcile.reasonInvoice",
      paid.invoices.length, fmtNumber,
      { numbers: invoiceNumbers(paid), vendor: paid.vendor_name });
  }
  const key = REASON[row.review_reason ?? ""];
  return key ? t(key) : "";
}

/** "4417", "4417, 4418, 4420 + 2": enough to know them by. */
export function invoiceNumbers(payment: VendorPayment): string {
  const numbers = payment.invoices.map((inv) => inv.invoice_number);
  const more = numbers.length - 3;
  return numbers.slice(0, 3).join(", ") + (more > 0 ? ` + ${fmtNumber(more)}` : "");
}

/** The category only an invoice gives a row: no picker offers it, and
 *  no rule can. */
export const VENDOR_INVOICE = "vendor_invoice";

export function answerCsv(row: BankTransactionRow): string {
  const a = ANSWER[row.answer ?? ""];
  if (!a) return "";
  const reason = reasonText(row);
  return reason ? `${t(a.label)}: ${reason}` : t(a.label);
}


/** How an ACH pull that is off the daily book is answered (owner,
 *  2026-12-16): up to the store's small difference, one click onto
 *  "ACH differences"; bigger, by which way it is off. A company never
 *  takes more than the money sent, so "more" has no P&L answer: the
 *  daily book is missing a send. */
export type AchOff = "small" | "less" | "more";

export function achOff(row: BankTransactionRow, smallCents: number): AchOff | null {
  const pull = row.ach_pull;
  if (row.review_reason !== "ach_amount_off" || !pull) return null;
  const diff = Math.abs(row.amount_cents) - pull.expected_cents;
  if (diff === 0) return null;
  if (smallCents > 0 && Math.abs(diff) <= smallCents) return "small";
  return diff < 0 ? "less" : "more";
}

/** The pull's difference in dollars, always positive. */
export function achOffAmount(row: BankTransactionRow): number {
  const pull = row.ach_pull;
  if (!pull) return 0;
  return Math.abs(Math.abs(row.amount_cents) - pull.expected_cents) / 100;
}

/** A bank row where it is answered: Reconcile, on its day. */
export function reconcileRowLink(
  day: string | null, description: string, tab: "reconciled" | "" = "reconciled",
): string {
  const on = day ?? "";
  return `/bank-transactions?${new URLSearchParams({
    ...(tab ? { tab } : {}), posted_from: on, posted_to: on, q: description,
  }).toString()}`;
}
