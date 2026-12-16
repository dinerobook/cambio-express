import { useState } from "react";

import {
  useReconcileExpected,
  type BankTransactionRow,
  type ExpectedRow,
} from "../api/bankSync";
import {
  ACH_STATUS_TONES, achStatusLabel, useAchPull, type AchPullRow, type AchStatus,
} from "../api/batches";
import { AchPullModal } from "./AchAutoReconcile";
import { AppLink, Button, DataTable, Pill, type DataColumn } from "./ui";
import { BooksCell } from "../routes/BankMatching";
import { hasPermission } from "../lib/permissions";
import { fmtMoney2 } from "../lib/formatters";
import { csvDate, formatDate } from "../lib/datetime";
import { csvMoney } from "../lib/csv";
import { t, useT } from "../i18n";
import styles from "./ReconcileParts.module.css";
import { ANSWER, reasonText } from "../lib/reconcile";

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
      {reason && <span className="ds-muted">{reason}</span>}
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
