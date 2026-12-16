import type { BankTransactionRow } from "../api/bankSync";
import type { PillTone } from "../components/ui";
import { fmtMoney2 } from "./formatters";
import { t, type MessageKey } from "../i18n";

// A bank row's one answer and reason, as the Reconcile page says
// them (BankSync INVARIANTS "One engine"; the server decides them).

export const ANSWER: Record<string, { label: MessageKey; tone: PillTone }> = {
  on_books: { label: "reconcile.answerOnBooks", tone: "accent" },
  ach: { label: "reconcile.answerAch", tone: "accent" },
  pl_line: { label: "reconcile.answerPl", tone: "info" },
  tag: { label: "reconcile.answerTag", tone: "neutral" },
  dismissed: { label: "reconcile.answerDismissed", tone: "neutral" },
  void: { label: "reconcile.answerVoid", tone: "neutral" },
  to_review: { label: "reconcile.answerToReview", tone: "warning" },
};

export const REASON: Record<string, MessageKey> = {
  entries_fit: "reconcile.reasonEntriesFit",
  not_on_books: "reconcile.reasonNotOnBooks",
  no_rule: "reconcile.reasonNoRule",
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
  const key = REASON[row.review_reason ?? ""];
  return key ? t(key) : "";
}

export function answerCsv(row: BankTransactionRow): string {
  const a = ANSWER[row.answer ?? ""];
  if (!a) return "";
  const reason = reasonText(row);
  return reason ? `${t(a.label)}: ${reason}` : t(a.label);
}

