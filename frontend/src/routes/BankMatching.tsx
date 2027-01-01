import { useState } from "react";

import {
  categoryLabels,
  dismissTransactions,
  keepTypedEntry,
  linkReturnChecks,
  matchTransaction,
  rejectMatch,
  rejectReturnCheck,
  restoreTransaction,
  unmatchTransaction,
  useBankCategories,
  useMatchCandidates,
  usePossibleDoubles,
  useRefreshBank,
  type BankTransactionRow,
  type MatchCandidate,
  type MatchedEntry,
  type PossibleDouble,
} from "../api/bankSync";
import {
  Alert, AppLink, Button, ConfirmDialog, DateInput, Empty, ErrorState, Field,
  Loading, Modal, Pill, useToast,
  type PillTone,
} from "../components/ui";
import { CheckNames } from "../components/ReturnedCheckMatch";
import { apiErrorMessage } from "../lib/api";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { formatDate } from "../lib/datetime";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { t, tn, tNodes, useT, type MessageKey } from "../i18n";
import {
  BOOKS_STATUS_LABELS, canDismissRow, dayGap, doublesCount,
} from "../lib/bankMatching";
import { hasPermission } from "../lib/permissions";
import { useHasMsb } from "../lib/useHasMsb";
import styles from "./BankTransactions.module.css";

// Bank transactions matched to daily book entries (BankSync
// INVARIANTS.md "Matching"). Everything here renders only for a
// store with bank matching switched on: the list response says so
// (`matching_enabled`) and every row carries `books_status`.
//
// One pill per row, one meaning per tone (UI-STANDARDS "Pills"):
// green = on the daily book (matched / added from bank), amber =
// a person decides (check match), grey = nothing yet (not on books,
// dismissed).

const PILL: Record<string, { label: MessageKey; tone: PillTone }> = {
  matched:      { label: BOOKS_STATUS_LABELS.matched,      tone: "accent" },
  added:        { label: BOOKS_STATUS_LABELS.added,        tone: "accent" },
  suggested:    { label: BOOKS_STATUS_LABELS.suggested,    tone: "warning" },
  not_on_books: { label: BOOKS_STATUS_LABELS.not_on_books, tone: "neutral" },
  dismissed:    { label: BOOKS_STATUS_LABELS.dismissed,    tone: "neutral" },
};

function entryText(e: MatchedEntry): string {
  return `${e.kind_label}, ${formatDate(e.report_date)}`;
}

/** Dismiss old bank rows (admin, confirmed, Restore undoes it), by
 *  ids or "on or before a date". */
function useDismiss(onDone: () => void) {
  const toast = useToast();
  const refresh = useRefreshBank();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function dismiss(body: { ids: number[] } | { before: string }) {
    setBusy(true); setErr(null);
    try {
      const r = await dismissTransactions(body);
      toast({
        message:
          tn("match.dismissedToast", r.dismissed, fmtNumber)
          + (r.skipped ? ` ${tn("match.skipped", r.skipped, fmtNumber)}` : ""),
        tone: "success",
      });
      onDone();
      refresh();
    } catch (e) {
      setErr(apiErrorMessage(e, t("match.dismissFailed")));
    } finally {
      setBusy(false);
    }
  }
  return { busy, err, setErr, dismiss };
}

/** "Dismiss N" for the rows ticked in the list. */
export function DismissTicked({
  ticked, onClearTicked,
}: { ticked: number[]; onClearTicked: () => void }) {
  const [open, setOpen] = useState(false);
  const { busy, err, setErr, dismiss } = useDismiss(() => { setOpen(false); onClearTicked(); });
  useT();
  if (ticked.length === 0) return null;
  return (
    <>
      <Button size="sm" tone="secondary" perm="bank_dismiss.update"
        onClick={() => { setErr(null); setOpen(true); }}>
        {t("match.dismissTicked", { count: fmtNumber(ticked.length) })}
      </Button>
      <ConfirmDialog
        open={open}
        title={tn("match.dismissTitle", ticked.length, fmtNumber)}
        message={t("match.dismissBody")}
        confirmLabel={t("match.dismiss")} confirmTone="danger" busy={busy} error={err}
        onConfirm={() => { void dismiss({ ids: ticked }); }}
        onCancel={() => setOpen(false)}
      />
    </>
  );
}

/** "Dismiss before a date": pick the date, then confirm. */
export function DismissBeforeDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [before, setBefore] = useState("");
  const [confirm, setConfirm] = useState(false);
  const close = () => { setConfirm(false); setBefore(""); onClose(); };
  const { busy, err, dismiss } = useDismiss(close);
  useT();
  return (
    <>
      <Modal
        open={open && !confirm}
        onClose={close}
        title={t("match.beforeTitle")}
        size="sm"
        actions={
          <>
            <Button tone="secondary" onClick={close}>{t("match.cancel")}</Button>
            <Button disabled={!before} onClick={() => setConfirm(true)}>{t("match.continue")}</Button>
          </>
        }
      >
        <p className={styles.modalLead}>{t("match.beforeLead")}</p>
        <Field label={t("match.onOrBefore")}>
          <DateInput value={before} onChange={(e) => setBefore(e.target.value)} />
        </Field>
      </Modal>
      <ConfirmDialog
        open={open && confirm}
        title={before ? t("match.beforeConfirm", { date: formatDate(before) }) : t("match.dismissShort")}
        message={t("match.dismissBody")}
        confirmLabel={t("match.dismiss")} confirmTone="danger" busy={busy} error={err}
        onConfirm={() => { void dismiss({ before }); }}
        onCancel={() => setConfirm(false)}
      />
    </>
  );
}

/** The row's daily-book pill and what can be done about it. */
export function BooksCell({ row }: { row: BankTransactionRow }) {
  const toast = useToast();
  const refresh = useRefreshBank();
  const [reviewing, setReviewing] = useState(false);
  const [confirm, setConfirm] = useState<"unmatch" | "dismiss" | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const status = row.books_status ?? "";
  const pill = PILL[status];
  const canEdit = hasPermission("bank_sync", "update");
  const hasMsb = useHasMsb();
  useT();

  async function run(fn: () => Promise<unknown>, done: string) {
    setBusy(true); setErr(null);
    try {
      await fn();
      toast({ message: done, tone: "success" });
      setConfirm(null);
      refresh();
    } catch (e) {
      setErr(apiErrorMessage(e, t("match.failed")));
    } finally {
      setBusy(false);
    }
  }

  if (!pill && !(status === "" && !row.category_slug)) return null;
  const entries = row.matched_entries ?? [];

  return (
    <div className={styles.booksCell}>
      {pill && <Pill tone={pill.tone}>{t(pill.label)}</Pill>}
      {status === "matched" && entries.length > 0 && (
        <AppLink
          to={`/daily/edit?date=${entries[0].report_date}`}
          className={styles.bookedLink}
          title={t("match.openDayTip")}
        >
          {entries.length === 1
            ? entryText(entries[0])
            : t("match.entries", {
              count: fmtNumber(entries.length), date: formatDate(entries[0].report_date),
            })}
        </AppLink>
      )}
      {status === "suggested" && canEdit && (
        <Button size="sm" tone="ghost" onClick={() => setReviewing(true)}>
          {t("match.review")}
        </Button>
      )}
      {(status === "not_on_books" || (status === "" && !row.category_slug))
        && canEdit && hasMsb && (
        <Button size="sm" tone="ghost" onClick={() => setReviewing(true)}>
          {t("match.find")}
        </Button>
      )}
      {status === "matched" && canEdit && (
        <Button size="sm" tone="ghost" onClick={() => { setErr(null); setConfirm("unmatch"); }}>
          {t("match.unmatch")}
        </Button>
      )}
      {canDismissRow(row) && (
        <Button size="sm" tone="ghost" perm="bank_dismiss.update"
          onClick={() => { setErr(null); setConfirm("dismiss"); }}>
          {t("match.dismiss")}
        </Button>
      )}
      {status === "dismissed" && (
        <Button size="sm" tone="ghost" perm="bank_dismiss.update" busy={busy}
          onClick={() => { void run(() => restoreTransaction(row.id), t("match.restored")); }}>
          {t("match.restore")}
        </Button>
      )}
      {err && !confirm && <span className={styles.errorMark} role="alert">⚠ {err}</span>}

      <ConfirmDialog
        open={confirm === "unmatch"}
        title={t("match.unmatchTitle")}
        message={
          entries.length > 0
            ? t("match.unmatchBody", { entry: entryText(entries[0]) })
            : t("match.nothingDeleted")
        }
        confirmLabel={t("match.unmatch")} confirmTone="danger" busy={busy} error={err}
        onConfirm={() => { void run(() => unmatchTransaction(row.id), t("match.unmatched")); }}
        onCancel={() => setConfirm(null)}
      />
      <ConfirmDialog
        open={confirm === "dismiss"}
        title={t("match.dismissOneTitle")}
        message={t("match.dismissOneBody")}
        confirmLabel={t("match.dismiss")} confirmTone="danger" busy={busy} error={err}
        onConfirm={() => { void run(() => dismissTransactions({ ids: [row.id] }), t("match.dismissedOne")); }}
        onCancel={() => setConfirm(null)}
      />
      {reviewing && (
        <MatchReviewModal row={row} onClose={() => setReviewing(false)} />
      )}
    </div>
  );
}

/** "Check match" / "Find in daily book": the entries this bank row
 *  could be, each with Yes / No. "No" on the last one lets a bank
 *  rule that waited for the answer tag the row, so the popup closes
 *  and says where the money went. */
export function MatchReviewModal({
  row, onClose,
}: {
  row: Pick<BankTransactionRow, "id" | "bank_date" | "posted_at" | "description" | "amount">;
  onClose: () => void;
}) {
  const toast = useToast();
  const refresh = useRefreshBank();
  const cands = useMatchCandidates(row.id);
  const labels = categoryLabels(useBankCategories().data);
  useT();
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const list = cands.data?.candidates ?? [];

  // `picked` null = "None of these".
  async function act(picked: MatchCandidate | null, yes: boolean) {
    const answered = picked ? [picked] : list;
    const c = answered[0];
    setBusy(`${yes ? "y" : "n"}${picked ? c.line_ids.join(",") : ""}`); setErr(null);
    try {
      if (yes) {
        await matchTransaction(row.id, c.line_ids);
        toast({ message: t("match.matchedTo", { kind: c.kind_label.toLowerCase(), date: formatDate(c.report_date) }), tone: "success" });
        refresh();
        onClose();
      } else {
        const slug = (await rejectMatch(
          row.id, [...new Set(answered.flatMap((x) => x.line_ids))],
        )).transaction?.category_slug;
        toast({
          message: slug
            ? t("match.keptApartOn", { line: labels.get(slug) ?? slug })
            : t("match.keptBoth"),
          tone: "success",
        });
        refresh();
        if (slug || answered.length === list.length) onClose();
        else void cands.refetch();
      }
    } catch (e) {
      setErr(apiErrorMessage(e, t("match.failed")));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={t("match.reviewTitle")}
      size="lg"
      actions={(
        <>
          {list.length > 1 && (
            <Button tone="secondary" busy={busy === "n"} disabled={busy != null}
              onClick={() => { void act(null, false); }}>
              {t("match.noneOfThese")}
            </Button>
          )}
          <Button tone="secondary" onClick={onClose}>{t("match.close")}</Button>
        </>
      )}
    >
      <p className={styles.modalLead}>
        {t("match.bankLine", { date: formatDate(row.bank_date || row.posted_at) })}{" "}
        <strong>{row.description || "—"}</strong>{" "}
        <span className={styles.amountNeutral}>{fmtMoney2(Math.abs(row.amount))}</span>
      </p>
      {err && <Alert tone="error">{err}</Alert>}
      {cands.isLoading ? (
        <Loading />
      ) : cands.isError ? (
        <ErrorState
          message={apiErrorMessage(cands.error, t("match.loadFailed"))}
          onRetry={() => { void cands.refetch(); }}
        />
      ) : list.length === 0 ? (
        <Empty>{t("match.noCandidates")}</Empty>
      ) : (
        <ul className={styles.candidateList}>
          {list.map((c) => {
            const key = c.line_ids.join(",");
            const entries = c.entries ?? [];
            return (
              <li key={key} className={styles.candidate}>
                <div>
                  <strong>{c.kind_label}</strong>{" "}
                  <AppLink to={`/daily/edit?date=${c.report_date}`}>
                    {formatDate(c.report_date)}
                  </AppLink>
                  {c.by_check_number && <> <Pill tone="accent">{t("match.sameCheck")}</Pill></>}
                  <div className={styles.candidateMeta}>
                    {entries.length > 1
                      ? t("match.addUp", {
                        count: fmtNumber(entries.length),
                        sum: entries.map((e) => fmtMoney2(e.amount)).join(" + "),
                      })
                      : fmtMoney2(entries[0]?.amount ?? 0)}
                    {entries.some((e) => e.note) && ` · ${entries.map((e) => e.note).filter(Boolean).join(", ")}`}
                    {` · ${dayGap(c.days_from_bank ?? 0)}`}
                  </div>
                </div>
                <div className={styles.headerActions}>
                  <Button size="sm" busy={busy === `y${key}`} disabled={busy != null}
                    onClick={() => { void act(c, true); }}>
                    {t("match.yes")}
                  </Button>
                  <Button size="sm" tone="secondary" busy={busy === `n${key}`} disabled={busy != null}
                    onClick={() => { void act(c, false); }}>
                    {t("match.no")}
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </Modal>
  );
}

function DayLink({ day }: { day: string }) {
  return <AppLink to={`/daily/edit?date=${day}`}>{formatDate(day)}</AppLink>;
}

/** Money that is probably in the books twice: typed by hand AND
 *  counted from the bank, as an entry the feed added (keeping the
 *  typed one removes it, so that asks first) or on a Monthly P&L
 *  line (`bank_entry` null: nothing to remove, so no confirm).
 *  Shown only when there is some. */
export function PossibleDoublesList() {
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const refresh = useRefreshBank();
  const doubles = usePossibleDoubles(true);
  const labels = categoryLabels(useBankCategories().data);
  useT();
  const [keep, setKeep] = useState<{ txn: number; line: number; day: string } | null>(null);
  const [busy, setBusy] = useState(false);
  // The row being answered: it stays answered until the list is read
  // again, so a second click can't send the answer twice.
  const [answering, setAnswering] = useState<string[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const rows = doubles.data?.rows ?? [];
  const returned = doubles.data?.returned_checks ?? [];
  if (rows.length === 0 && returned.length === 0) return null;
  const keyOf = (d: PossibleDouble) => `${d.transaction.id}:${d.typed_entry.id}`;
  async function answer(key: string, fn: () => Promise<unknown>, done: string) {
    setAnswering((a) => [...a, key]);
    try {
      await fn();
      toast({ message: done, tone: "success" });
    } catch (e) {
      setAnswering((a) => a.filter((x) => x !== key));
      toastApiError(e, t("match.failed"));
    }
    refresh();
  }
  const canFix = hasPermission("bank_sync", "update");
  const canDelete = hasPermission("daily_book", "delete");

  return (
    <>
      <p className={styles.modalLead}>{t("match.doublesLead")}</p>
      <ul className={styles.candidateList}>
        {rows.map((d) => (
          <li key={d.transaction.id} className={styles.candidate}>
            <div>
              <strong>{d.typed_entry.kind_label} {fmtMoney2(d.typed_entry.amount)}</strong>
              <div className={styles.candidateMeta}>
                {d.bank_entry ? tNodes("match.typedOn", {
                  typed: <DayLink day={d.typed_entry.report_date} />,
                  bank: <DayLink day={d.bank_entry.report_date} />,
                }) : tNodes("match.typedOnLine", {
                  typed: <DayLink day={d.typed_entry.report_date} />,
                  bank: formatDate(d.transaction.bank_date),
                  line: labels.get(d.transaction.category_slug) ?? d.transaction.category_slug,
                })}
                {d.transaction.description && ` · ${d.transaction.description}`}
              </div>
              {canFix && d.bank_entry && !canDelete && (
                <div className={styles.candidateMeta}>{t("match.needsDelete")}</div>
              )}
            </div>
            {canFix && (
              <div className={styles.headerActions}>
                {d.bank_entry ? canDelete && (
                  <Button size="sm" onClick={() => {
                    setErr(null);
                    setKeep({ txn: d.transaction.id, line: d.typed_entry.id, day: d.bank_entry?.report_date ?? "" });
                  }}>
                    {t("match.keepTyped")}
                  </Button>
                ) : (
                  <Button size="sm" disabled={answering.includes(keyOf(d))}
                    onClick={() => {
                      void answer(keyOf(d),
                        () => keepTypedEntry(d.transaction.id, d.typed_entry.id),
                        t("match.countedOnce"));
                    }}>
                    {t("match.yes")}
                  </Button>
                )}
                <Button size="sm" tone="secondary" disabled={answering.includes(keyOf(d))}
                  onClick={() => {
                    void answer(keyOf(d),
                      () => rejectMatch(d.transaction.id, [d.typed_entry.id]),
                      t("match.keptBoth"));
                  }}>
                  {t(d.bank_entry ? "match.notSame" : "match.no")}
                </Button>
              </div>
            )}
          </li>
        ))}
        {returned.map((d) => {
          const key = `rc:${d.transaction.id}`;
          return (
            <li key={key} className={styles.candidate}>
              <div>
                <strong>{t("reconcile.answerReturned")} {fmtMoney2(d.candidate.amount)}</strong>{" "}
                <CheckNames checks={d.candidate.checks} />
                <div className={styles.candidateMeta}>
                  {t("retMatch.doubleOn", {
                    day: formatDate(d.transaction.bank_date),
                    line: labels.get(d.transaction.category_slug) ?? d.transaction.category_slug,
                  })}
                  {d.transaction.description && ` · ${d.transaction.description}`}
                </div>
              </div>
              {canFix && (
                <div className={styles.headerActions}>
                  <Button size="sm" disabled={answering.includes(key)}
                    onClick={() => {
                      void answer(key, () => linkReturnChecks(
                        d.transaction.id, d.candidate.checks.map((c) => c.id),
                      ), t("match.countedOnce"));
                    }}>
                    {t("match.yes")}
                  </Button>
                  <Button size="sm" tone="secondary" disabled={answering.includes(key)}
                    onClick={() => {
                      void answer(key, () => rejectReturnCheck(d.transaction.id), t("match.keptBoth"));
                    }}>
                    {t("match.no")}
                  </Button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <ConfirmDialog
        open={keep != null}
        title={t("match.removeTitle")}
        message={keep ? t("match.removeBody", { date: formatDate(keep.day) }) : ""}
        confirmLabel={t("match.removeCopy")} confirmTone="danger" busy={busy} error={err}
        onConfirm={async () => {
          if (!keep) return;
          setBusy(true); setErr(null);
          try {
            await keepTypedEntry(keep.txn, keep.line);
            toast({ message: t("match.removed"), tone: "success" });
            setKeep(null);
            refresh();
          } catch (e) {
            setErr(apiErrorMessage(e, t("match.removeFailed")));
          } finally {
            setBusy(false);
          }
        }}
        onCancel={() => setKeep(null)}
      />
    </>
  );
}

/** The list in a popup. Says so when the last one is answered,
 *  instead of leaving an empty box. */
export function PossibleDoublesDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const doubles = usePossibleDoubles(open);
  useT();
  return (
    <Modal open={open} size="lg" onClose={onClose} title={t("match.doublesTitle")}
      actions={<Button tone="secondary" onClick={onClose}>{t("match.close")}</Button>}>
      {doubles.data && doublesCount(doubles.data) === 0
        ? <Empty>{t("match.doublesNone")}</Empty>
        : <PossibleDoublesList />}
    </Modal>
  );
}

/** One line where the total may be wrong (Reconcile's Needs you, the
 *  Monthly P&L), for someone who can answer it. `month` ("2026-11")
 *  keeps to money that month's P&L may count twice. */
export function PossibleDoublesNotice({ month }: { month?: string }) {
  const allowed = hasPermission("bank_sync", "read") && hasPermission("bank_sync", "update");
  const doubles = usePossibleDoubles(allowed);
  const [open, setOpen] = useState(false);
  useT();
  const count = doublesCount(doubles.data, month);
  if (!allowed || (count === 0 && !open)) return null;
  return (
    <>
      {count > 0 && (
        <Alert tone="warning">
          {tn("reconcile.doublesNote", count, fmtNumber)}{" "}
          <Button size="sm" tone="secondary" onClick={() => setOpen(true)}>
            {t("reconcile.doublesCheck")}
          </Button>
        </Alert>
      )}
      <PossibleDoublesDialog open={open} onClose={() => setOpen(false)} />
    </>
  );
}
