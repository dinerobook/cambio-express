import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  acceptBankSuggestions,
  useReconcileExpected,
  useRefreshBank,
  type BankTransactionRow,
  type ExpectedRow,
  type VendorPayment,
} from "../api/bankSync";
import type { BankCategoryGroup } from "../api/bankSync";
import {
  ACH_STATUS_TONES, acceptAchPull, achDaysLabel, achStatusLabel, unmatchAchPull,
  type AchPullRow, type AchStatus,
} from "../api/batches";
import { AchPullByKey, AchPullModal } from "./AchAutoReconcile";
import { useChangeAchDays } from "../lib/useChangeAchDays";
import { LinkedReturnedCheck, ReturnedCheckModal } from "./ReturnedCheckMatch";
import {
  FindVendorInvoice, VendorInvoiceAnswers, VendorInvoiceOfRow,
} from "./VendorInvoiceMatch";
import { BankCategoryCell } from "./BankCategoryCell";
import {
  AppLink, Button, ConfirmDialog, DataTable, Pill, useToast, type DataColumn,
} from "./ui";
import { BooksCell, MatchReviewModal } from "../routes/BankMatching";
import { apiErrorMessage } from "../lib/api";
import { hasPermission } from "../lib/permissions";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { csvDate, formatDate, formatDayLabel } from "../lib/datetime";
import { csvMoney } from "../lib/csv";
import { t, tn, useT } from "../i18n";
import styles from "./ReconcileParts.module.css";
import { ANSWER, achOff, achOffAmount, invoiceNumbers, reasonText } from "../lib/reconcile";
import { useCanJoinInvoices } from "../lib/useCanJoinInvoices";

// The Reconcile page's own parts (one place to reconcile, owner
// 2026-12-16; BankSync INVARIANTS "One engine"). The server gives each
// bank row ONE answer and, when a person is still needed, the reason
// (`answer`, `review_reason`, `ach_pull` on BankTransactionRow); these
// only show it. The Expected tab lists what the books say should reach
// the bank and has no bank row yet.

/** "What it is": the one answer, and the reason or the pull. */
export function AnswerCell({ row, panel }: {
  row: BankTransactionRow;
  /** In the opened row, which says the reason and the invoices itself. */
  panel?: boolean;
}) {
  useT();
  const a = ANSWER[row.answer ?? ""];
  if (!a) return null;
  const pull = row.ach_pull;
  const reason = reasonText(row);
  return (
    <div className={styles.answer}>
      <Pill tone={a.tone}>{t(a.label)}</Pill>
      {pull && (
        <span className="ds-muted">
          {t("reconcile.achPull", { company: pull.company, day: formatDate(pull.scheduled_on) })}
        </span>
      )}
      {row.answer === "transfer" && row.transfer_account && (
        <span className="ds-muted">
          {t("reconcile.transferWith", { account: row.transfer_account })}
        </span>
      )}
      {row.answer === "vendor_invoice" && row.vendor_payment && !panel && (
        <span className="ds-muted">
          {`${row.vendor_payment.vendor_name}: ${invoiceNumbers(row.vendor_payment)}`}
        </span>
      )}
      {reason && !panel && <span className="ds-muted">{reason}</span>}
    </div>
  );
}

/** Needs you → "What to do": the row's question in plain words and
 *  the one or two answers that settle it (owner, 2026-12-16). The
 *  answers are the ones the page already had, brought to the row:
 *  the ACH pull's Accept / Unmatch, the daily book match picker, the
 *  category picker with its "Make a rule" (= always do this). */
export function NextStep({
  row, groups, labels, bookable, smallCents, onChanged, onMakeRule,
}: {
  row: BankTransactionRow;
  groups: BankCategoryGroup[] | undefined;
  labels: Map<string, string>;
  bookable: Set<string>;
  /** The store's small ACH difference, in cents. */
  smallCents: number;
  onChanged: () => void;
  onMakeRule: () => void;
}) {
  useT();
  const [picking, setPicking] = useState(false);
  const [pickingCheck, setPickingCheck] = useState(false);
  const reason = reasonText(row);
  const canEdit = hasPermission("bank_sync", "update");
  // The checks carry customers' names: without that box the row keeps
  // the plain category picker.
  const canPickCheck = canEdit && hasPermission("return_checks", "read");
  const canJoin = useCanJoinInvoices();
  const asksInvoice = row.review_reason === "vendor_invoice";
  // Money out may have paid a vendor though nothing fits by itself: the
  // invoice is typed with another day, or not at all yet.
  const findInvoice = canJoin && !asksInvoice && !row.ach_pull
    && (row.vendor_payment != null
      || (row.amount_cents < 0 && PLAIN_QUESTIONS.has(row.review_reason ?? "no_rule")))
    && <FindVendorInvoice row={row} />;
  const category = (
    <BankCategoryCell
      row={row} groups={groups} labels={labels} bookable={bookable}
      onChanged={onChanged} onMakeRule={onMakeRule}
    />
  );
  return (
    <div className={styles.step}>
      {reason && <span className={styles.question}>{reason}</span>}
      {row.review_reason === "ach_amount_off" && (
        <AchAnswers row={row} smallCents={smallCents} />
      )}
      {row.review_reason === "entries_fit" && canEdit && (
        <div className={styles.actions}>
          <Button size="sm" onClick={() => setPicking(true)}>{t("reconcile.pickEntry")}</Button>
        </div>
      )}
      {row.review_reason === "not_on_books" && (
        <div className={styles.actions}>
          {category}
          {canEdit && (
            <Button size="sm" tone="ghost" onClick={() => setPicking(true)}>
              {t("reconcile.findEntry")}
            </Button>
          )}
        </div>
      )}
      {(row.review_reason === "no_rule" || row.review_reason === "transfer_alone"
        || row.review_reason === "invoice_changed" || !row.review_reason) && (
        <>
          {canEdit && <LastTime row={row} labels={labels} onAsk={() => setPicking(true)} />}
          {category}
        </>
      )}
      {asksInvoice && (canJoin && row.vendor_payment
        ? <VendorInvoiceAnswers row={row} /> : (
          <>
            {canEdit && <span className="ds-muted">{t("vendorPaid.notYours")}</span>}
            {category}
          </>
        ))}
      {row.review_reason === "returned_check" && (canPickCheck ? (
        <div className={styles.actions}>
          <Button size="sm" onClick={() => setPickingCheck(true)}>{t("retMatch.which")}</Button>
        </div>
      ) : category)}
      {findInvoice && <div className={styles.actions}>{findInvoice}</div>}
      {pickingCheck && <ReturnedCheckModal row={row} onClose={() => setPickingCheck(false)} />}
      {picking && <MatchReviewModal row={row} onClose={() => setPicking(false)} />}
    </div>
  );
}

/** What nothing recognised: a person says what the money was for. */
const PLAIN_QUESTIONS = new Set([
  "no_rule", "transfer_alone", "not_on_books", "invoice_changed",
]);

/** "Last time: Rent  [Use it]": what the store picked for the same
 *  words before. `onAsk`: somebody may have typed this money already,
 *  so ask which entry it is instead of tagging it. */
function LastTime({ row, labels, onAsk }: {
  row: BankTransactionRow; labels: Map<string, string>; onAsk: () => void;
}) {
  useT();
  const { busy, accept } = useAcceptLastTime();
  const slug = row.suggested_slug;
  if (!slug) return null;
  return (
    <div className={styles.actions}>
      <span>{t("reconcile.lastTime", { category: labels.get(slug) ?? slug })}</span>
      <Button size="sm" busy={busy} disabled={busy}
        onClick={() => { void accept([row.id], onAsk); }}>
        {t("reconcile.useIt")}
      </Button>
    </div>
  );
}

/** Above the list: use last time's category on every row shown that
 *  has one. Rows it had to leave stay, each with its question. */
export function LastTimeForAll({ rows }: { rows: BankTransactionRow[] | undefined }) {
  useT();
  const { busy, accept } = useAcceptLastTime();
  const ids = (rows ?? []).filter((r) => r.suggested_slug).map((r) => r.id);
  if (ids.length < 2 || !hasPermission("bank_sync", "update")) return null;
  return (
    <Button size="sm" tone="secondary" busy={busy} disabled={busy}
      onClick={() => { void accept(ids); }}>
      {tn("reconcile.lastTimeAll", ids.length, fmtNumber)}
    </Button>
  );
}

function useAcceptLastTime() {
  const toast = useToast();
  const refresh = useRefreshBank();
  const [busy, setBusy] = useState(false);
  async function accept(ids: number[], onAsk?: () => void) {
    setBusy(true);
    try {
      const res = await acceptBankSuggestions(ids);
      if (onAsk && res.maybe_in_daily_book) {
        onAsk();
        return;
      }
      const left = res.locked + res.maybe_in_daily_book;
      toast({
        message: tn("plTx.accepted", res.accepted, fmtNumber)
          + (left ? ` ${tn("plTx.acceptLeft", left, fmtNumber)}` : ""),
        tone: res.accepted ? "success" : "info",
      });
      refresh();
    } catch (e) {
      toast({ message: apiErrorMessage(e, t("plTx.acceptFailed")), tone: "error" });
    } finally {
      setBusy(false);
    }
  }
  return { busy, accept };
}

/** The answers to an ACH pull that is off the daily book: small →
 *  one click onto "ACH differences"; the bank took less → a company
 *  credit or bonus, or the daily book is missing something; it took
 *  more → the daily book is missing a send. Other days add up to it
 *  (a pull late around a holiday) → those days, first. Always: change
 *  its days, not this pull.
 *  Never answered by itself; every answer can be undone. */
function AchAnswers({ row, smallCents }: { row: BankTransactionRow; smallCents: number }) {
  useT();
  const qc = useQueryClient();
  const refreshBank = useRefreshBank();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [changing, setChanging] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const saveDays = useChangeAchDays();
  const pull = row.ach_pull;
  const off = achOff(row, smallCents);
  if (!pull || pull.schedule_id == null || !off) return null;
  const scheduleId = pull.schedule_id;
  const amount = fmtMoney2(achOffAmount(row));
  const refresh = () => {
    refreshBank();
    return qc.invalidateQueries({ queryKey: ["batches"] });
  };

  const fits = pull.suggested_days ?? [];

  async function run(fn: () => Promise<unknown>, done?: string) {
    setBusy(true); setErr(null);
    try {
      await fn();
      if (done) toast({ message: done, tone: "success" });
      setConfirm(false);
      await refresh();
    } catch (e) {
      setErr(apiErrorMessage(e, t("reconcile.answerFailed")));
    } finally {
      setBusy(false);
    }
  }
  const accept = (plSlug: string) => run(() => acceptAchPull({
    schedule_id: scheduleId, scheduled_on: pull.scheduled_on,
    bank_transaction_id: row.id, pl_slug: plSlug,
  }), t("reconcile.achAccepted"));
  const days = (pull.days ?? []).map((d) => (
    <AppLink key={d} to={`/daily/edit?date=${d}`} title={t("reconcile.openDay")}>
      {formatDayLabel(d)}
    </AppLink>
  ));

  return (
    <div className={styles.actions}>
      {fits.length > 0 && (
        <Button size="sm" perm="batches.update" busy={busy}
          onClick={() => { void run(() => saveDays(scheduleId, pull.scheduled_on, fits)); }}>
          {t("reconcile.achCovers", { days: achDaysLabel(fits) })}
        </Button>
      )}
      {off === "small" && (
        <Button size="sm" perm="batches.update" busy={busy}
          onClick={() => { void accept("ach_differences"); }}>
          {t("reconcile.achSmall", { amount })}
        </Button>
      )}
      {off === "less" && (
        <Button size="sm" perm="batches.update" busy={busy}
          tone={fits.length ? "secondary" : "primary"}
          onClick={() => { void accept("pl_mt_commission_in_bank"); }}>
          {t("reconcile.achCredit", { amount })}
        </Button>
      )}
      {off !== "small" && !fits.length && days.length > 0 && (
        <span className={styles.dayLinks}>
          {t(off === "less" ? "reconcile.achBookMissing" : "reconcile.achSendMissing")}{" "}
          {days.flatMap((d, i) => (i ? [" · ", d] : [d]))}
        </span>
      )}
      {hasPermission("batches", "read") && (
        <Button size="sm" tone="ghost" perm="batches.update" disabled={busy}
          onClick={() => setChanging(true)}>
          {t("ach.changeDays")}
        </Button>
      )}
      {changing && (
        <AchPullByKey changeDays scheduleId={scheduleId} scheduledOn={pull.scheduled_on}
          onClose={() => setChanging(false)} />
      )}
      <Button size="sm" tone="ghost" perm="batches.update" disabled={busy}
        onClick={() => { setErr(null); setConfirm(true); }}>
        {t("reconcile.achNotThis")}
      </Button>
      {err && !confirm && <span className={styles.error} role="alert">{err}</span>}
      <ConfirmDialog
        open={confirm}
        title={t("ach.unmatchTitle")}
        message={t("ach.unmatchMessage")}
        confirmLabel={t("reconcile.achNotThis")}
        confirmTone="danger" busy={busy} error={err}
        onConfirm={() => {
          void run(() => unmatchAchPull({ schedule_id: scheduleId, scheduled_on: pull.scheduled_on }),
            t("ach.unmatched"));
        }}
        onCancel={() => setConfirm(false)}
      />
    </div>
  );
}

/** What opens under a row: everything about it in one place, the
 *  daily book match (with its own Yes / No / Unmatch / Dismiss) and
 *  the ACH pull it belongs to. */
export function RowPanel({ row, matching }: { row: BankTransactionRow; matching: boolean }) {
  useT();
  const [pullOpen, setPullOpen] = useState(false);
  const canJoin = useCanJoinInvoices();
  const pull = row.ach_pull;
  const reason = reasonText(row);
  // A row with another answer, or money that came back, is joined from
  // here; one that waits with money out has its button on the row.
  const findInvoice = canJoin && !pull && !row.vendor_payment && (
    row.answer === "pl_line" || row.answer === "tag"
    || (row.answer === "to_review" && row.amount_cents > 0));
  return (
    <div className={styles.panel}>
      <AnswerCell row={row} panel />
      {reason && <p className="ds-muted">{reason}</p>}
      {row.answer === "returned_check" && hasPermission("return_checks", "read")
        && <LinkedReturnedCheck row={row} />}
      <VendorInvoiceOfRow row={row} canSay={canJoin} />
      {matching && row.answer !== "returned_check" && row.answer !== "vendor_invoice"
        && <BooksCell row={row} />}
      {findInvoice && <div className={styles.actions}><FindVendorInvoice row={row} /></div>}
      {pull && pull.schedule_id != null && hasPermission("batches", "read") && (
        <div>
          <Button size="sm" tone="secondary" onClick={() => setPullOpen(true)}>
            {t("reconcile.openPull")}
          </Button>
          {pullOpen && (
            <AchPullByKey
              scheduleId={pull.schedule_id}
              scheduledOn={pull.scheduled_on}
              onClose={() => setPullOpen(false)}
            />
          )}
        </div>
      )}
    </div>
  );
}

/** "Maxi ACH pull", "Check 1042 to Frio Distributing", a deposit. */
function expectedWhat(r: ExpectedRow): string {
  if (r.kind === "ach_pull") return t("reconcile.achPullOf", { company: r.label });
  if (r.kind !== "vendor_check") return r.label;
  const number = r.vendor_payment?.invoices[0].check_number;
  return number ? t("vendorPaid.checkTo", { number, vendor: r.label })
    : t("vendorPaid.checkToPlain", { vendor: r.label });
}

/** The invoice the check was written for, or all of them in the list. */
function checkInvoices(payment: VendorPayment): string {
  const [first, ...more] = payment.invoices;
  // By its digits: one may be written "#0107", another "107".
  const q = first.check_number.replace(/\D/g, "").replace(/^0+/, "");
  return more.length === 0 ? `/purchase-invoices/${first.id}`
    : `/purchase-invoices?${new URLSearchParams({ q }).toString()}`;
}

function expectedStatus(status: string): AchStatus {
  return status as AchStatus;
}

/** Reconcile → Expected: on the books, not in the bank yet. */
export function ExpectedTable() {
  useT();
  const expected = useReconcileExpected(true);
  const [open, setOpen] = useState<AchPullRow | null>(null);
  const columns: DataColumn<ExpectedRow>[] = [
    {
      key: "day", header: t("reconcile.colDay"), sortBy: (r) => r.day, sortFirst: "desc",
      kind: "date", render: (r) => formatDate(r.day),
      csv: (r) => csvDate(r.day),
    },
    {
      // By the name: one vendor's checks stand together.
      key: "what", header: t("reconcile.colWhat"), sortBy: (r) => r.label,
      render: (r) => r.kind === "entry" ? (
        <AppLink to={`/daily/edit?date=${r.day}`} title={t("reconcile.openDay")}>
          {r.label}
        </AppLink>
      ) : r.vendor_payment ? (
        <AppLink to={checkInvoices(r.vendor_payment)} fallback="text">
          {expectedWhat(r)}
        </AppLink>
      ) : expectedWhat(r),
      csv: expectedWhat,
    },
    {
      key: "status", header: t("reconcile.colStatus"),
      render: (r) => (
        <Pill tone={ACH_STATUS_TONES[expectedStatus(r.status)] ?? "neutral"}>
          {achStatusLabel(expectedStatus(r.status))}
        </Pill>
      ),
      csv: (r) => achStatusLabel(expectedStatus(r.status)),
    },
    {
      key: "amount", header: t("reconcile.colExpected"), align: "right",
      sortBy: (r) => r.amount, sortFirst: "desc",
      render: (r) => <span className="ds-mono">{fmtMoney2(r.amount)}</span>,
      csv: (r) => csvMoney(r.amount),
    },
  ];
  return (
    <>
      <DataTable
        columns={columns}
        rows={expected.data?.rows}
        rowKey={(r) => r.kind === "ach_pull"
          ? `pull-${r.pull?.schedule_id}-${r.pull?.scheduled_on}`
          : r.kind === "vendor_check" ? `check-${r.vendor_payment?.invoices[0].id}`
            : `entry-${r.entry_id}`}
        onRowClick={(r) => { if (r.pull) setOpen(r.pull); }}
        rowOpens={(r) => r.pull != null}
        rowLabel={(r) => t("reconcile.openExpected", { what: expectedWhat(r), day: formatDate(r.day) })}
        isLoading={expected.isLoading}
        isError={expected.isError}
        error={expected.error}
        onRetry={() => { void expected.refetch(); }}
        emptyTitle={t("reconcile.expectedEmpty")}
      />
      {open && <AchPullModal row={open} onClose={() => setOpen(null)} />}
    </>
  );
}
