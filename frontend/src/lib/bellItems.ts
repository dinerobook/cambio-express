import type { BellItem, BellKind } from "../api/bell";
import { addDaysIso, formatDayLabel } from "./datetime";
import { fmtMoney2, fmtNumber } from "./formatters";
import { t, type MessageKey } from "../i18n";

// The one table that turns a bell item from the server into words,
// an icon and a link. The server sends only a kind and its numbers
// (api/Modules/Notifications/Services/bell); everything a person
// reads lives here, through the translator (`t`, keys `bell.*` in
// src/i18n/en.ts and es.ts).
//
// `Record<BellKind, …>`: a kind added on the server without its row
// here fails `npm run build` (the kinds come from the generated
// OpenAPI types), and tests/Modules/Notifications/test_bell_registry.py
// fails too. Rules for a new row: UI-STANDARDS §11 "The bell".

export type BellIcon = "book" | "cash" | "bank" | "check" | "invite";

export interface BellContext {
  /** The store's day the answer was built for (`store_day`). */
  storeDay: string;
}

export interface BellItemSpec {
  icon: BellIcon;
  /** One line, sentence case, says what is wrong. */
  title: (item: BellItem, ctx: BellContext) => string;
  /** One short line of specifics: the day, the amount. */
  detail: (item: BellItem, ctx: BellContext) => string;
  /** The page that fixes it. Checked with `canAccess` before the
   *  row is shown — no access, no control. */
  to: (item: BellItem, ctx: BellContext) => string;
  /** About the person, not the store (an invite to another store):
   *  no dismiss button, it goes once they answer it. The server's
   *  `PERSONAL_SOURCES` (api/Modules/Notifications/Services/bell). */
  personal?: true;
}

/** "Yesterday" / "Today" against the store's day, else the weekday
 *  label ("Sat, Nov 1, 2026"), in the person's language. */
export function dayWords(day: string | null | undefined, storeDay: string): string {
  if (!day) return "";
  if (day === storeDay) return t("bell.today");
  if (day === addDaysIso(storeDay, -1)) return t("bell.yesterday");
  return formatDayLabel(day);
}

function money(cents: number | null | undefined): string {
  return fmtMoney2((cents ?? 0) / 100);
}

/** One of two keys by count, the number through `fmtNumber`. */
function counted(n: number, one: MessageKey, many: MessageKey): string {
  return n === 1 ? t(one) : t(many, { count: fmtNumber(n) });
}

export const BELL_ITEMS: Record<BellKind, BellItemSpec> = {
  "daily_book.unlocked": {
    icon: "book",
    title: (i) => counted(i.count, "bell.unlockedOne", "bell.unlockedMany"),
    detail: (i, c) => (i.count === 1
      ? dayWords(i.day, c.storeDay)
      : t("bell.unlockedOldest", { day: dayWords(i.day, c.storeDay) })),
    to: (i) => `/daily/edit?date=${i.day ?? ""}`,
  },
  "daily_book.due_back": {
    icon: "cash",
    title: (i) => t(i.urgency === "overdue"
      ? "bell.dueBackOverdue" : "bell.dueBackToday"),
    detail: (i, c) => [
      counted(i.count, "bell.entryOne", "bell.entryMany"),
      money(i.amount_cents),
      ...(i.urgency === "overdue"
        ? [t("bell.since", { day: dayWords(i.day, c.storeDay) })] : []),
    ].join(" · "),
    to: (_i, c) => `/daily/edit?date=${c.storeDay}`,
  },
  "bank.to_check": {
    icon: "bank",
    title: (i) => counted(i.count, "bell.bankOne", "bell.bankMany"),
    detail: (i) => t(i.view === "review"
      ? "bell.bankReview" : "bell.bankUncategorized"),
    // The Bank page opens on its To reconcile tab, the same rule.
    to: () => "/bank-transactions",
  },
  "batches.ach_review": {
    icon: "bank",
    title: (i) => counted(i.count, "bell.achOne", "bell.achMany"),
    detail: (i, c) => t("bell.achSince", { day: dayWords(i.day, c.storeDay) }),
    // A pull whose bank row needs a person is counted by the bank
    // item (Needs you); what is left here has no bank row picked yet,
    // so it opens Reconcile's Waiting for the bank tab.
    to: () => "/bank-transactions?tab=expected",
  },
  "return_checks.pending": {
    icon: "check",
    title: (i) => counted(i.count, "bell.checksOne", "bell.checksMany"),
    detail: (i, c) => [
      money(i.amount_cents),
      t("bell.checksOldest", { day: dayWords(i.day, c.storeDay) }),
    ].join(" · "),
    to: () => "/return-checks?status=pending",
  },
  "check_cashing.ctr_due": {
    icon: "check",
    title: (i) => counted(i.count, "bell.ctrOne", "bell.ctrMany"),
    detail: (i, c) => t("bell.ctrDue", { day: dayWords(i.day, c.storeDay) }),
    to: () => "/check-cashing/compliance",
  },
  // The register sold under a department number no department holds
  // (never set up, or its department was deleted; owner, 2026-12-10).
  "departments.missing": {
    icon: "book",
    title: (i) => counted(i.count, "bell.deptMissingOne", "bell.deptMissingMany"),
    detail: (i, c) => t("bell.deptMissingSince", { day: dayWords(i.day, c.storeDay) }),
    to: () => "/account/departments",
  },
  "payment_types.unplaced": {
    icon: "book",
    title: (i) => counted(i.count, "bell.payUnplacedOne", "bell.payUnplacedMany"),
    detail: (i, c) => t("bell.payUnplacedSince", { day: dayWords(i.day, c.storeDay) }),
    to: () => "/account/chart-of-accounts?tab=payments",
  },
  // Goods that came in and count nowhere until somebody checks the
  // invoice with the paper.
  "purchases.to_verify": {
    icon: "check",
    title: (i) => counted(i.count, "bell.toVerifyOne", "bell.toVerifyMany"),
    detail: () => t("bell.toVerifyDetail"),
    to: () => "/purchase-invoices?tab=to_verify",
  },
  // A purchase raised what items cost: look at their prices.
  "price_book.cost_up": {
    icon: "cash",
    title: (i) => counted(i.count, "bell.costUpOne", "bell.costUpMany"),
    detail: () => t("bell.costUpDetail"),
    to: () => "/price-book?tab=checks",
  },
  "store_invite.pending": {
    icon: "invite",
    title: (i) => counted(i.count, "bell.inviteOne", "bell.inviteMany"),
    detail: () => t("bell.inviteDetail"),
    to: () => "/invites",
    personal: true,
  },
};
