import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";

import {
  createReturnCheckPayment,
  deleteReturnCheck,
  deleteReturnCheckPayment,
  markFraud,
  RETURN_CHECK_PAYMENT_METHODS,
  RETURN_CHECK_STATUS_TONES,
  paymentMethodLabel,
  returnCheckStatusLabel,
  markLoss,
  reopenReturnCheck,
  updateReturnCheck,
  useReturnCheck,
  useReturnCheckPayments,
  type ReturnCheckPaymentRow,
  type ReturnCheckWriteBody, useRefreshReturnChecks,
} from "../api/returnChecks";
import { ApiError, apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { hasPermission } from "../lib/permissions";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import { fmtMoney2 } from "../lib/formatters";
import { Empty,
  Alert, Button, Card, ConfirmDialog, DateInput, EmptyState, ErrorState,
  Field,
  FormActions, Input, Loading, MoneyInput, PageHeader, PageShell, Pill,
  SectionTitle, Select, Table, tdStyle, thStyle,
  useToast,
} from "../components/ui";
import { ReturnedCheckBank } from "../components/ReturnedCheckMatch";
import { ReturnCheckFields } from "../components/ReturnCheckFields";
import {
  canSaveReturnCheck, emptyReturnCheck, errorField, returnCheckBody,
  useBatchChoices,
} from "../lib/returnCheckDraft";
import styles from "./ReturnCheckForm.module.css";
import { formatDate, todayIso } from "../lib/datetime";
import { leftAt } from "../lib/places";
import { PageCrumbs } from "../components/PageCrumbs";
import { PageState } from "../components/PageState";
import { tNodes, useT, type MessageKey } from "../i18n";

/** A status change: what it does and the words its button and
 *  confirm popup use. */
interface Transition {
  fn: (id: number, on: string) => Promise<unknown>;
  label: MessageKey;
  title: MessageKey;
  failed: MessageKey;
  reopen: boolean;
}
const MARK_LOSS = {
  fn: markLoss, label: "returnCheck.markLoss", title: "returnCheck.markLossTitle",
  failed: "returnCheck.markLossFailed", reopen: false,
} as const satisfies Transition;
const MARK_FRAUD = {
  fn: markFraud, label: "returnCheck.markFraud", title: "returnCheck.markFraudTitle",
  failed: "returnCheck.markFraudFailed", reopen: false,
} as const satisfies Transition;
const REOPEN = {
  fn: (id) => reopenReturnCheck(id), label: "returnCheck.reopen", title: "returnCheck.reopenTitle",
  failed: "returnCheck.reopenFailed", reopen: true,
} as const satisfies Transition;

// A returned check's own page at /app/return-checks/:id/edit: its
// details (the same fields as the Add popup, ReturnCheckFields), the
// status-transition buttons (Mark loss / Mark fraud / Reopen) and its
// paybacks. Adding a check is the popup (ReturnCheckFormModal; owner,
// 2026-12-04).
//
// Per-payment write endpoints (record / delete) ship in a follow-
// up PR — here we only show what's already on file.

export default function ReturnCheckForm() {
  const t = useT();
  const { id } = useParams<{ id?: string }>();
  // Edit only: Add is the popup on the list and on a batch's page.
  const rcId = Number(id);
  const navigate = useNavigate();
  const toast = useToast();
  const identity = getCurrentIdentity();
  const refresh = useRefreshReturnChecks();

  const detail = useReturnCheck(rcId);
  const payments = useReturnCheckPayments(rcId);
  const emptyForm = emptyReturnCheck(null);
  const [form, setForm] = useState<ReturnCheckWriteBody>(emptyForm);
  // Baseline = last-saved values; the form is "dirty" when it drifts
  // from this. Seeded from the server row on edit, reset after a save.
  const [baseline, setBaseline] = useState<ReturnCheckWriteBody>(emptyForm);
  const [busy,  setBusy]  = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [field, setField] = useState<string | null>(null);

  useEffect(() => {
    if (!detail.data) return;
    const r = detail.data.return_check;
    const hydrated: ReturnCheckWriteBody = {
      bounced_on:       r.bounced_on,
      customer_name:    r.customer_name,
      company_name:     r.company_name,
      check_number:     r.check_number,
      payer_bank:       r.payer_bank,
      amount:           r.amount,
      return_check_fee: r.return_check_fee,
      notes:            r.notes,
      batch_id:         r.batch_id ?? null,
      routing_number:   r.routing_number ?? "",
      account_number:   r.account_number ?? "",
    };
    // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate local editable form + dirty baseline from server-fetched return-check on edit
    setForm(hydrated);
    setBaseline(hydrated);
  }, [detail.data]);

  const isDirty = JSON.stringify(form) !== JSON.stringify(baseline);
  // Browser prompt on close/refresh + in-app discard confirm on Cancel.
  const guard = useUnsavedGuard(isDirty && !busy, {
    message: t("returnCheck.unsavedMessage"),
  });

  const { options: batchOptions, picked } = useBatchChoices(form.batch_id);

  const backTo = "/return-checks";
  function leave() {
    navigate(leftAt(backTo), { replace: true });
  }
  function onCancel() {
    guard.confirmLeave(leave);
  }

  function set<K extends keyof ReturnCheckWriteBody>(
    key: K, value: ReturnCheckWriteBody[K],
  ) {
    setForm((f) => ({ ...f, [key]: value }));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null); setField(null);
    setBusy(true);
    try {
      await updateReturnCheck(rcId, returnCheckBody(form, picked));
      // The list (and this check's detail) are cached; without this
      // the list shows the old row until the cache goes stale.
      void refresh();
      toast({ message: t("returnCheck.updated"), tone: "success" });
      guard.proceed(() => navigate(leftAt(backTo), { replace: true }));
    } catch (err) {
      setError(
        err instanceof ApiError
          ? apiErrorMessage(err, t("returnCheck.saveFailed"))
          : t("returnCheck.saveFailed"),
      );
      setField(errorField(err));
    } finally {
      setBusy(false);
    }
  }

  // Status transitions are gated through a ConfirmDialog.  The
  // pending action carries the API fn + the human label so the
  // dialog body can render the right wording.
  const [pendingTransition, setPendingTransition] =
    useState<Transition | null>(null);
  // The day a loss counts on the P&L (Mark loss / Mark fraud).
  const [lostOn, setLostOn] = useState(() => todayIso());
  const [transitionError, setTransitionError] = useState<string | null>(null);

  // Delete (a check typed by mistake). Only offered while the check
  // has no paybacks; the server refuses otherwise.
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const hasPayments = (payments.data?.payments.length ?? 0) > 0;

  async function onDelete() {
    setDeleteError(null); setBusy(true);
    try {
      await deleteReturnCheck(rcId);
      void refresh();
      toast({ message: t("returnCheck.deleted"), tone: "success" });
      // A batched check goes back to its batch (now one check lighter).
      const batchId = detail.data?.return_check.batch_id;
      const after = batchId ? `/return-checks/batches/${batchId}` : backTo;
      guard.proceed(() => navigate(after, { replace: true }));
    } catch (err) {
      setDeleteError(apiErrorMessage(err, t("returnCheck.deleteFailed")));
    } finally {
      setBusy(false);
    }
  }

  async function doTransition() {
    if (!pendingTransition) return;
    const { fn, failed } = pendingTransition;
    setTransitionError(null); setBusy(true);
    try {
      await fn(rcId, lostOn);
      // The status moved: refresh this check AND the list behind it.
      await refresh();
      setPendingTransition(null);
    } catch (err) {
      setTransitionError(
        apiErrorMessage(err, t(failed)),
      );
    } finally {
      setBusy(false);
    }
  }

  if (identity?.store_id == null) {
    return (
      <PageState
        maxWidth="62rem" current={t("returnCheck.editTitle")} title={t("returnCheck.editTitle")}
      >
        <Empty>{t("returnCheck.formSignIn")}</Empty>
      </PageState>
    );
  }

  if (detail.isError && !detail.data) {
    return (
      <PageState
        maxWidth="62rem" current={t("returnCheck.editTitle")} title={t("returnCheck.number", { id: rcId })}
      >
        <ErrorState
          message={t("returnCheck.loadFailed")}
          onRetry={() => void detail.refetch()}
          busy={detail.isFetching}
        />
      </PageState>
    );
  }

  if (detail.isLoading || !detail.data) {
    return <PageState
      maxWidth="62rem" current={t("returnCheck.editTitle")} title={t("returnCheck.editTitle")}
    />;
  }

  const bouncedOn = detail.data.return_check.bounced_on;
  const status = detail.data?.return_check.status ?? "pending";
  const recovered = detail.data?.return_check.recovered_total ?? 0;
  // Total the customer owes = face amount + any returned-check fee.
  // The recovery workflow (remaining balance, payment cap, the
  // "recovered of X" strip) pays down to this, not the bare amount.
  const totalDue = (Number(form.amount) || 0) + (Number(form.return_check_fee) || 0);

  return (
    <PageShell maxWidth="62rem">

      <PageCrumbs current={t("returnCheck.editTitle")} />

      <PageHeader
        title={t("returnCheck.number", { id: rcId })}
      />

      <div className={styles.statusBar}>
        <div className={styles.statusBarInfo}>
          <Pill tone={RETURN_CHECK_STATUS_TONES[status] ?? "neutral"} dot>
            {returnCheckStatusLabel(status)}
          </Pill>
          <span className={styles.statusMeta}>
            {tNodes("returnCheck.recoveredOf", {
              recovered: <span className="ds-mono">{fmtMoney2(recovered)}</span>,
              total: <span className="ds-mono">{fmtMoney2(totalDue)}</span>,
            })}
          </span>
        </div>
        <div className={styles.transitionRow}>
          {status === "pending" && (
            <>
              <Button
                tone="danger" size="sm"
                onClick={() => setPendingTransition(MARK_LOSS)}
                disabled={busy}
              >
                {t(MARK_LOSS.label)}
              </Button>
              <Button
                tone="danger" size="sm"
                onClick={() => setPendingTransition(MARK_FRAUD)}
                disabled={busy}
              >
                {t(MARK_FRAUD.label)}
              </Button>
            </>
          )}
          {/* Reopen is only for written-off checks (loss / fraud) —
              the "customer paid after we wrote it off" case. A
              Recovered check has no Reopen: to undo it, remove a
              payment below (which reverts it to pending). */}
          {(status === "loss" || status === "fraud") && (
            <Button
              tone="secondary" size="sm"
              onClick={() => setPendingTransition(REOPEN)}
              disabled={busy}
            >
              {t(REOPEN.label)}
            </Button>
          )}
        </div>
      </div>

      <Card>
        <SectionTitle>{t("returnCheck.recoveryPayments")}</SectionTitle>
        {status === "pending" && (
          <RecordPaymentForm
            rcId={rcId}
            remaining={Math.max(0, totalDue - recovered)}
            disabled={busy}
          />
        )}
        {(status === "loss" || status === "fraud") && (
          <p className={styles.statusLine}>
            {tNodes("returnCheck.closedAs", {
              status: <strong>{returnCheckStatusLabel(status).toLowerCase()}</strong>,
            })}
          </p>
        )}
        {payments.isLoading && <Loading />}
        {payments.data && payments.data.payments.length === 0 && (
          <EmptyState title={t("returnCheck.noPayments")} />
        )}
        {payments.data && payments.data.payments.length > 0 && (
          <PaymentsTable
            rows={payments.data.payments}
            rcId={rcId}
            canDelete={status !== "loss" && status !== "fraud"}
          />
        )}
      </Card>

      <ReturnedCheckBank checkId={rcId} />

      <form
        onSubmit={onSubmit}
        className="ds-form"
      >
        <Card>
          <SectionTitle>{t("returnCheck.checkDetails")}</SectionTitle>
          <ReturnCheckFields form={form} set={set} field={field} options={batchOptions} />
        </Card>

        {error && <Alert tone="error">{error}</Alert>}

        {hasPayments && hasPermission("return_checks", "delete") && (
          <p className={styles.statusLine}>{t("returnCheck.deleteHint")}</p>
        )}

        <FormActions guard={guard}>
          {payments.data && !hasPayments && (
            <Button type="button" tone="danger" perm="return_checks.delete"
              disabled={busy} onClick={() => setConfirmDelete(true)}>
              {t("returnCheck.delete")}
            </Button>
          )}
          <Button type="button" tone="secondary" onClick={onCancel}>
            {t("common.cancel")}
          </Button>
          <Button
            type="submit" busy={busy}
            disabled={busy || !canSaveReturnCheck(form, picked)}
          >
            {busy ? t("transfer.saving") : t("transfer.saveChanges")}
          </Button>
        </FormActions>
      </form>

      <ConfirmDialog
        open={pendingTransition != null}
        title={pendingTransition ? t(pendingTransition.title) : ""}
        message={
          pendingTransition?.reopen
            ? t("returnCheck.reopenMessage")
            : (
              <>
                <p>{t("returnCheck.finalMessage")}</p>
                <Field label={t("returnCheck.lostOn")} tip={t("returnCheck.lostOnHint")}>
                  <DateInput
                    value={lostOn}
                    isDayDisabled={(iso) => iso > todayIso() || iso < bouncedOn}
                    onChange={(e) => setLostOn(e.target.value)}
                  />
                </Field>
              </>
            )
        }
        confirmLabel={pendingTransition ? t(pendingTransition.label) : t("common.confirm")}
        confirmTone={pendingTransition?.reopen ? "primary" : "danger"}
        busy={busy}
        error={transitionError}
        onConfirm={() => { void doTransition(); }}
        onCancel={() => { setPendingTransition(null); setTransitionError(null); }}
      />

      <ConfirmDialog
        open={confirmDelete}
        title={t("returnCheck.deleteTitle")}
        message={t("returnCheck.deleteMessage")}
        confirmLabel={t("returnCheck.delete")}
        confirmTone="danger"
        busy={busy}
        error={deleteError}
        onConfirm={() => { void onDelete(); }}
        onCancel={() => { setConfirmDelete(false); setDeleteError(null); }}
      />
    </PageShell>
  );
}


function RecordPaymentForm({
  rcId, remaining, disabled,
}: {
  rcId: number;
  remaining: number;
  disabled: boolean;
}) {
  const t = useT();
  const refresh = useRefreshReturnChecks();
  const [paidOn,  setPaidOn]  = useState(() => todayIso());
  const [amount,  setAmount]  = useState(0);
  const [method,  setMethod]  = useState<string>(RETURN_CHECK_PAYMENT_METHODS[0]);
  const [note,    setNote]    = useState("");
  const [busy,    setBusy]    = useState(false);
  const [error,   setError]   = useState<string | null>(null);

  // The remaining cap is enforced server-side too, but render the
  // limit hint so a cashier doesn't tab over to a calculator.
  const cap = remaining;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!Number.isFinite(amount) || amount <= 0) {
      setError(t("daily.amountPositive"));
      return;
    }
    const amt = amount;
    if (cap <= 0) {
      setError(t("returnCheck.fullyRecovered"));
      return;
    }
    setBusy(true);
    try {
      await createReturnCheckPayment(rcId, {
        paid_on: paidOn,
        amount: amt,
        method,
        note,
      });
      // Refetch parent + payments so the totals strip + table flip.
      // Detail, payments AND the list: a payment moves the check's
      // recovered total and can flip it to recovered.
      void refresh();
      setAmount(0); setNote("");
    } catch (err) {
      setError(
        apiErrorMessage(err, t("returnCheck.recordFailed")),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className={styles.paymentForm}>
      <div className={styles.paymentFormGrid}>
        <Field label={t("transfer.date")}>
          <DateInput
            required
            value={paidOn}
            onChange={(e) => setPaidOn(e.target.value)}
            disabled={busy || disabled}
          />
        </Field>
        <MoneyInput
          label={t("dash.amount")}
          hint={cap > 0 ? t("returnCheck.upTo", { amount: fmtMoney2(cap) }) : undefined}
          value={amount}
          onChange={setAmount}
          disabled={busy || disabled || cap <= 0}
        />
        <Field
          label={t("returnCheck.method")}
          hint={t(method === "cash" ? "returnCheck.cashHint" : "returnCheck.bankHint")}
        >
          <Select
            value={method}
            onChange={(e) => setMethod(e.target.value)}
            disabled={busy || disabled}
          >
            {RETURN_CHECK_PAYMENT_METHODS.map((m) => (
              <option key={m} value={m}>{paymentMethodLabel(m)}</option>
            ))}
          </Select>
        </Field>
        <Field label={t("returnCheck.noteOptional")}>
          <Input
            type="text" maxLength={200}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            disabled={busy || disabled}
            placeholder={t("returnCheck.notePlaceholder")}
          />
        </Field>
      </div>
      {error && <Alert tone="error">{error}</Alert>}
      <div className={styles.paymentFormActions}>
        <Button
          type="submit" busy={busy}
          disabled={busy || disabled || cap <= 0 || !amount}
        >
          {busy ? t("returnCheck.recording") : t("returnCheck.recordPayment")}
        </Button>
      </div>
    </form>
  );
}


function PaymentsTable({
  rows, rcId, canDelete,
}: {
  rows: ReturnCheckPaymentRow[];
  rcId: number;
  canDelete: boolean;
}) {
  const t = useT();
  const refresh = useRefreshReturnChecks();
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pendingRemove, setPendingRemove] =
    useState<ReturnCheckPaymentRow | null>(null);

  async function doRemove() {
    if (!pendingRemove) return;
    const p = pendingRemove;
    setError(null);
    setBusyId(p.id);
    try {
      await deleteReturnCheckPayment(rcId, p.id);
      // Detail, payments AND the list: a payment moves the check's
      // recovered total and can flip it to recovered.
      void refresh();
      setPendingRemove(null);
    } catch (err) {
      setError(
        apiErrorMessage(err, t("returnCheck.removeFailed")),
      );
    } finally {
      setBusyId(null);
    }
  }

  return (
    <>
      <Table>
        <thead>
          <tr>
            <th style={thStyle}>{t("returnCheck.paidOn")}</th>
            <th style={{ ...thStyle, textAlign: "right" }}>{t("dash.amount")}</th>
            <th style={thStyle}>{t("returnCheck.method")}</th>
            <th style={thStyle}>{t("returnCheck.notes")}</th>
            {canDelete && <th style={thStyle} aria-label={t("common.actions")} />}
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.id}>
              <td style={tdStyle}>
                <span className={styles.monoMuted}>{formatDate(p.paid_on)}</span>
              </td>
              <td style={{ ...tdStyle, textAlign: "right" }}>
                <span className="ds-mono">{fmtMoney2(p.amount)}</span>
              </td>
              <td style={tdStyle}>{paymentMethodLabel(p.method)}</td>
              <td style={tdStyle}>{p.notes || "—"}</td>
              {canDelete && (
                <td style={{ ...tdStyle, textAlign: "right" }}>
                  <Button
                    tone="danger" size="sm"
                    perm="return_checks.delete"
                    busy={busyId === p.id}
                    disabled={busyId !== null}
                    onClick={() => setPendingRemove(p)}
                  >
                    {busyId === p.id ? t("returnCheck.removing") : t("returnCheck.remove")}
                  </Button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </Table>
      <ConfirmDialog
        open={pendingRemove != null}
        title={t("returnCheck.removeTitle")}
        message={
          pendingRemove
            ? t("returnCheck.removeMessage", {
                amount: fmtMoney2(pendingRemove.amount), date: formatDate(pendingRemove.paid_on),
              })
            : ""
        }
        confirmLabel={t("returnCheck.remove")}
        confirmTone="danger"
        busy={busyId != null}
        error={error}
        onConfirm={() => { void doRemove(); }}
        onCancel={() => { setPendingRemove(null); setError(null); }}
      />
    </>
  );
}


