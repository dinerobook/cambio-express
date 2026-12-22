import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  useReconcileExpected,
  useRefreshBank,
  type BankTransactionRow,
  type ExpectedRow,
} from "../api/bankSync";
import type { BankCategoryGroup } from "../api/bankSync";
import {
  ACH_STATUS_TONES, acceptAchPull, achStatusLabel, unmatchAchPull, useAchPull,
  type AchPullRow, type AchStatus,
} from "../api/batches";
import { AchPullModal } from "./AchAutoReconcile";
import { BankCategoryCell } from "./BankCategoryCell";
import {
  AppLink, Button, ConfirmDialog, DataTable, Pill, useToast, type DataColumn,
} from "./ui";
import { BooksCell, MatchReviewModal } from "../routes/BankMatching";
import { apiErrorMessage } from "../lib/api";
import { hasPermission } from "../lib/permissions";
import { fmtMoney2 } from "../lib/formatters";
import { csvDate, formatDate, formatDayLabel } from "../lib/datetime";
import { csvMoney } from "../lib/csv";
import { t, useT } from "../i18n";
import styles from "./ReconcileParts.module.css";
import { ANSWER, achOff, achOffAmount, reasonText } from "../lib/reconcile";

// The Reconcile page's own parts (one place to reconcile, owner
// 2026-12-16; BankSync INVARIANTS "One engine"). The server gives each
// bank row ONE answer and, when a person is still needed, the reason
// (`answer`, `review_reason`, `ach_pull` on BankTransactionRow); these
// only show it. The Expected tab lists what the books say should reach
// the bank and has no bank row yet.

/** "What it is": the one answer, and the reason or the pull. */
export function AnswerCell({ row }: { row: BankTransactionRow }) {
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
      {reason && <span className="ds-muted">{reason}</span>}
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
  const reason = reasonText(row);
  const canEdit = hasPermission("bank_sync", "update");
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
        || !row.review_reason) && category}
      {picking && <MatchReviewModal row={row} onClose={() => setPicking(false)} />}
    </div>
  );
}

/** The answers to an ACH pull that is off the daily book: small →
 *  one click onto "ACH differences"; the bank took less → a company
 *  credit or bonus, or the daily book is missing something; it took
 *  more → the daily book is missing a send. Always: not this pull.
 *  Never answered by itself; every answer can be undone. */
function AchAnswers({ row, smallCents }: { row: BankTransactionRow; smallCents: number }) {
  useT();
  const qc = useQueryClient();
  const refreshBank = useRefreshBank();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const pull = row.ach_pull;
  const off = achOff(row, smallCents);
  if (!pull || pull.schedule_id == null || !off) return null;
  const scheduleId = pull.schedule_id;
  const amount = fmtMoney2(achOffAmount(row));
  const refresh = () => {
    refreshBank();
    return qc.invalidateQueries({ queryKey: ["batches"] });
  };

  async function run(fn: () => Promise<unknown>, done: string) {
    setBusy(true); setErr(null);
    try {
      await fn();
      toast({ message: done, tone: "success" });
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
      {off === "small" && (
        <Button size="sm" perm="batches.update" busy={busy}
          onClick={() => { void accept("ach_differences"); }}>
          {t("reconcile.achSmall", { amount })}
        </Button>
      )}
      {off === "less" && (
        <Button size="sm" perm="batches.update" busy={busy}
          onClick={() => { void accept("pl_mt_commission_in_bank"); }}>
          {t("reconcile.achCredit", { amount })}
        </Button>
      )}
      {off !== "small" && days.length > 0 && (
        <span className={styles.dayLinks}>
          {t(off === "less" ? "reconcile.achBookMissing" : "reconcile.achSendMissing")}{" "}
          {days.flatMap((d, i) => (i ? [" · ", d] : [d]))}
        </span>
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
  const pull = row.ach_pull;
  const reason = reasonText(row);
  return (
    <div className={styles.panel}>
      <AnswerCell row={row} />
      {reason && <p className="ds-muted">{reason}</p>}
      {matching && <BooksCell row={row} />}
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

/** The ACH pull popup, opened from a bank row or the Expected tab:
 *  waits for the pull's detail, then the same popup as ACH batches. */
function AchPullByKey({
  scheduleId, scheduledOn, onClose,
}: { scheduleId: number; scheduledOn: string; onClose: () => void }) {
  const detail = useAchPull(scheduleId, scheduledOn);
  if (!detail.data) return null;
  return <AchPullModal row={detail.data.pull} onClose={onClose} />;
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
      key: "day", header: t("reconcile.colDay"),
      render: (r) => formatDate(r.day),
      csv: (r) => csvDate(r.day),
    },
    {
      key: "what", header: t("reconcile.colWhat"),
      render: (r) => r.kind === "ach_pull"
        ? t("reconcile.achPullOf", { company: r.label })
        : (
          <AppLink to={`/daily/edit?date=${r.day}`} title={t("reconcile.openDay")}>
            {r.label}
          </AppLink>
        ),
      csv: (r) => r.kind === "ach_pull" ? t("reconcile.achPullOf", { company: r.label }) : r.label,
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
      render: (r) => <span className="ds-mono">{fmtMoney2(r.amount)}</span>,
      csv: (r) => csvMoney(r.amount),
    },
  ];
  return (
    <>
      <p className="ds-muted">{t("reconcile.expectedHelp")}</p>
      <DataTable
        columns={columns}
        rows={expected.data?.rows}
        rowKey={(r) => r.kind === "ach_pull"
          ? `pull-${r.pull?.schedule_id}-${r.pull?.scheduled_on}`
          : `entry-${r.entry_id}`}
        onRowClick={(r) => { if (r.pull) setOpen(r.pull); }}
        rowLabel={(r) => t("reconcile.openExpected", { what: r.label, day: formatDate(r.day) })}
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
