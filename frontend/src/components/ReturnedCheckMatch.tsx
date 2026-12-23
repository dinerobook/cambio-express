import { useState } from "react";

import {
  linkReturnChecks, rejectReturnCheck, uncategorizeTransaction,
  useCheckBank, useRefreshBank, useReturnCheckCandidates,
  type BankTransactionRow, type ReturnCheckCandidate, type ReturnCheckRef,
} from "../api/bankSync";
import { ReturnCheckFormModal } from "./ReturnCheckFormModal";
import {
  Alert, AppLink, Button, Card, Empty, ErrorState, InfoTip, Loading, Modal, Pill,
  SectionTitle, useToast,
} from "./ui";
import { apiErrorMessage } from "../lib/api";
import { hasPermission } from "../lib/permissions";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { formatDate } from "../lib/datetime";
import { t, tn, useT } from "../i18n";
import styles from "../routes/BankTransactions.module.css";

// A returned check and the bank row that took it back are one event,
// counted once (owner, 2026-12-23; BankSync INVARIANTS "Returned
// checks"). Reconcile asks "which check is it?" here; the check's own
// page shows its bank side.

/** The checks behind an answer, each a link to its page. */
export function CheckNames({ checks }: { checks: ReturnCheckRef[] }) {
  useT();
  return (
    <>
      {checks.map((c, i) => (
        <span key={c.id}>
          {i > 0 && ", "}
          <AppLink to={`/return-checks/${c.id}/edit`}>{c.customer_name || `#${c.id}`}</AppLink>
          {c.check_number && ` #${c.check_number}`}
        </span>
      ))}
    </>
  );
}

function candidateKey(c: ReturnCheckCandidate): string {
  return c.checks.map((x) => x.id).join(",");
}

/** "Which returned check is it?": the ones already typed, add it as a
 *  new one, or say it is not a returned check. */
export function ReturnedCheckModal({
  row, onClose,
}: {
  row: Pick<BankTransactionRow, "id" | "bank_date" | "posted_at" | "description" | "amount">;
  onClose: () => void;
}) {
  useT();
  const toast = useToast();
  const refresh = useRefreshBank();
  const query = useReturnCheckCandidates(row.id);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const list = query.data?.candidates ?? [];
  const day = (row.bank_date || row.posted_at).slice(0, 10);

  async function run(key: string, fn: () => Promise<unknown>, done: string) {
    setBusy(key); setErr(null);
    try {
      await fn();
      toast({ message: done, tone: "success" });
      refresh();
      onClose();
    } catch (e) {
      setErr(apiErrorMessage(e, t("reconcile.answerFailed")));
      refresh();
    } finally {
      setBusy(null);
    }
  }

  if (adding) {
    return (
      <ReturnCheckFormModal
        start={{ bounced_on: day, amount: Math.abs(row.amount) }}
        onClose={() => setAdding(false)}
        onCreated={(check) => {
          setAdding(false);
          // The server may have linked it already; asking again is safe.
          void run("add", () => linkReturnChecks(row.id, [check.id]), t("retMatch.linked"));
        }}
      />
    );
  }
  return (
    <Modal
      open onClose={onClose} size="lg" title={t("retMatch.title")} disabled={busy != null}
      actions={(
        <>
          <Button tone="secondary" busy={busy === "no"} disabled={busy != null}
            onClick={() => { void run("no", () => rejectReturnCheck(row.id), t("retMatch.notOne")); }}>
            {t("retMatch.no")}
          </Button>
          <Button tone={list.length ? "secondary" : "primary"} perm="return_checks.create"
            busy={busy === "add"} disabled={busy != null} onClick={() => setAdding(true)}>
            {t("retMatch.add")}
          </Button>
        </>
      )}
    >
      <p className={styles.modalLead}>
        {t("match.bankLine", { date: formatDate(day) })}{" "}
        <strong>{row.description || "—"}</strong>{" "}
        <span className={styles.amountNeutral}>{fmtMoney2(Math.abs(row.amount))}</span>
        <InfoTip text={t("retMatch.lead")} />
      </p>
      {err && <Alert tone="error">{err}</Alert>}
      {query.isLoading ? <Loading /> : query.isError ? (
        <ErrorState
          message={apiErrorMessage(query.error, t("returnCheck.loadFailed"))}
          onRetry={() => { void query.refetch(); }}
        />
      ) : list.length === 0 ? <Empty>{t("retMatch.none")}</Empty> : (
        <ul className={styles.candidateList}>
          {list.map((c) => {
            const key = candidateKey(c);
            return (
              <li key={key} className={styles.candidate}>
                <div>
                  <CheckNames checks={c.checks} />
                  <div className={styles.candidateMeta}>
                    {c.checks.length > 1 && `${tn("retMatch.batchOf", c.checks.length, fmtNumber)} · `}
                    {t("retMatch.cameBack", { date: formatDate(c.returned_on) })}
                    {` · ${fmtMoney2(c.amount)}`}
                  </div>
                </div>
                <Button size="sm" busy={busy === key} disabled={busy != null}
                  onClick={() => {
                    void run(key, () => linkReturnChecks(row.id, c.checks.map((x) => x.id)),
                      t("retMatch.linked"));
                  }}>
                  {t("retMatch.yes")}
                </Button>
              </li>
            );
          })}
        </ul>
      )}
    </Modal>
  );
}

/** A done row's returned check, with Undo. */
export function LinkedReturnedCheck({ row }: { row: BankTransactionRow }) {
  useT();
  const toast = useToast();
  const refresh = useRefreshBank();
  const query = useReturnCheckCandidates(row.id);
  const [busy, setBusy] = useState(false);
  const linked = query.data?.linked ?? [];
  if (linked.length === 0) return null;
  return (
    <div>
      <CheckNames checks={linked} />{" "}
      <Button size="sm" tone="ghost" perm="bank_sync.update" busy={busy} disabled={busy}
        onClick={() => {
          setBusy(true);
          uncategorizeTransaction(row.id)
            .then(refresh)
            .catch((e: unknown) => toast({
              message: apiErrorMessage(e, t("reconcile.answerFailed")), tone: "error",
            }))
            .finally(() => setBusy(false));
        }}>
        {t("retMatch.undo")}
      </Button>
    </div>
  );
}

/** The check's own page: the bank transaction that took it back, or
 *  the ones it could be. For someone who may read the bank. */
export function ReturnedCheckBank({ checkId }: { checkId: number }) {
  useT();
  const toast = useToast();
  const refresh = useRefreshBank();
  const allowed = hasPermission("bank_sync", "read");
  const query = useCheckBank(checkId, allowed);
  const [busy, setBusy] = useState<number | null>(null);
  if (!allowed || !query.data) return null;
  const { linked } = query.data;
  const rows = linked ? [linked] : query.data.candidates ?? [];
  return (
    <Card>
      <SectionTitle>{t("retMatch.bankTitle")}</SectionTitle>
      {rows.length === 0 && (
        <p className="ds-muted">
          {t("retMatch.bankNone")}<InfoTip text={t("retMatch.bankNoneTip")} />
        </p>
      )}
      {rows.length > 0 && !linked && <p className="ds-muted">{t("retMatch.bankMaybe")}</p>}
      <ul className={styles.candidateList}>
        {rows.map((r) => (
          <li key={r.id} className={styles.candidate}>
            <div>
              <strong>{r.description || "—"}</strong>
              <div className={styles.candidateMeta}>
                {`${formatDate(r.bank_date || r.posted_at)} · ${r.account_label} · ${fmtMoney2(Math.abs(r.amount))}`}
              </div>
            </div>
            {linked ? <Pill tone="accent">{t("retMatch.countedOnce")}</Pill> : (
              <Button size="sm" perm="bank_sync.update" busy={busy === r.id} disabled={busy != null}
                onClick={() => {
                  setBusy(r.id);
                  linkReturnChecks(r.id, [checkId])
                    .then(() => toast({ message: t("retMatch.linked"), tone: "success" }))
                    .catch((e: unknown) => toast({
                      message: apiErrorMessage(e, t("reconcile.answerFailed")), tone: "error",
                    }))
                    .finally(() => { setBusy(null); refresh(); });
                }}>
                {t("match.yes")}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
