import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import {
  categoryLabels, joinVendorInvoices, rejectVendorInvoices, uncategorizeTransaction,
  useBankCategories, useRefreshBank, useVendorInvoicesToPick, useVendorPayments,
  type BankTransactionRow, type VendorInvoiceRef, type VendorPayment,
} from "../api/bankSync";
import { useVendors } from "../api/catalog";
import { InvoiceTicks } from "./InvoiceTicks";
import {
  Alert, AppLink, Button, ButtonLink, EmptyState, ErrorState, Field, InfoTip, Loading, Modal,
  ModalActions, Pill, Select, useToast,
} from "./ui";
import { apiErrorMessage } from "../lib/api";
import { formatDate } from "../lib/datetime";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { paidWord } from "../lib/invoicePayment";
import { cents } from "../lib/itemPrice";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { t, tn, useT } from "../i18n";
import bank from "../routes/BankTransactions.module.css";
import styles from "./VendorInvoiceMatch.module.css";

// The bank row that paid a vendor's invoice (owner, 2026-12-31; Catalog
// SCENARIOS "The bank row that paid it"). Reconcile asks it on the row,
// with Yes and No; "Which invoice is it?" is for more than one that
// fits, and for a row nothing fits. The server decides what may belong
// together; the invoice alone is on the Retail P&L, once.

type Row = Pick<
  BankTransactionRow, "id" | "bank_date" | "posted_at" | "description" | "amount_cents"
>;

/** One way to save an answer: its words, and Undo on the toast, for the
 *  row leaves the list with the answer. */
function useAnswer(row: Pick<Row, "id" | "amount_cents">, popup?: {
  onSaved: () => void;
  onRefused: (why: string) => void;
}) {
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const refresh = useRefreshBank();
  const labels = categoryLabels(useBankCategories().data);
  const [busy, setBusy] = useState<string | null>(null);

  async function undo(invoices: number) {
    setBusy("undo");
    try {
      await uncategorizeTransaction(row.id);
      toast({ message: tn("vendorPaid.undone", invoices, fmtNumber), tone: "success" });
    } catch (err) {
      toastApiError(err, t("reconcile.answerFailed"));
    }
    await refresh();
    setBusy(null);
  }
  /** `save` says what was done; `undoes`: how many invoices Undo is for. */
  async function run(key: string, save: () => Promise<string>, undoes = 0) {
    setBusy(key);
    try {
      toast({
        message: await save(), tone: "success",
        ...(undoes > 0 && {
          action: { label: t("retMatch.undo"), onClick: () => { void undo(undoes); } },
        }),
      });
      popup?.onSaved();
    } catch (err) {
      if (popup) {
        popup.onRefused(apiErrorMessage(err, t("reconcile.answerFailed")));
        setBusy(null);
        return;
      }
      // Somebody else may have answered: the row leaves with its list,
      // so the reason is not said on it.
      toastApiError(err, t("reconcile.answerFailed"));
    }
    await refresh();
    setBusy(null);
  }
  return {
    busy, undo,
    join: (key: string, invoices: VendorInvoiceRef[]) => run(key, async () => {
      await joinVendorInvoices(row.id, invoices.map((inv) => inv.id));
      return tn(
        row.amount_cents > 0 ? "vendorPaid.cameBack" : "vendorPaid.joined",
        invoices.length, fmtNumber, { number: invoices[0].invoice_number });
    }, invoices.length),
    refuse: (invoices: number) => run("no", async () => {
      // A rule that waited for the answer may have the row now.
      const slug = (await rejectVendorInvoices(row.id)).transaction?.category_slug;
      return slug ? t("vendorPaid.notOneOn", { line: labels.get(slug) ?? slug })
        : tn("vendorPaid.notOne", invoices, fmtNumber);
    }),
  };
}

/** The row's question, answered where it stands: one fits → Yes or No;
 *  several → see them. */
export function VendorInvoiceAnswers({ row }: { row: BankTransactionRow }) {
  useT();
  const answer = useAnswer(row);
  const [picking, setPicking] = useState(false);
  const payment = row.vendor_payment;
  if (!payment) return null;
  const busy = answer.busy != null;
  return (
    <div className={bank.booksCell}>
      {row.vendor_choices === 1 ? (
        <>
          <Button size="sm" busy={answer.busy === "yes"} disabled={busy}
            onClick={() => { void answer.join("yes", payment.invoices); }}>
            {tn("vendorPaid.yes", payment.invoices.length, fmtNumber)}
          </Button>
          <Button size="sm" tone="ghost" busy={answer.busy === "no"} disabled={busy}
            onClick={() => { void answer.refuse(payment.invoices.length); }}>
            {t("vendorPaid.no")}
          </Button>
        </>
      ) : (
        <Button size="sm" onClick={() => setPicking(true)}>{t("vendorPaid.which")}</Button>
      )}
      {picking && <VendorInvoiceModal row={row} onClose={() => setPicking(false)} />}
    </div>
  );
}

/** "Find the vendor's invoice": on a row nothing fits, and on one that
 *  has another answer already. */
export function FindVendorInvoice({ row }: { row: BankTransactionRow }) {
  useT();
  const [picking, setPicking] = useState(false);
  return (
    <>
      <Button size="sm" tone="ghost" onClick={() => setPicking(true)}>
        {t("vendorPaid.find")}
      </Button>
      {picking && <VendorInvoiceModal row={row} onClose={() => setPicking(false)} />}
    </>
  );
}

/** "Frio Distributing: 4417, 4418", each a link to the invoice. */
function Invoices({ payment }: { payment: VendorPayment }) {
  return (
    <span className={styles.names}>
      <strong>{payment.vendor_name}</strong>{": "}
      {payment.invoices.map((inv, i) => (
        <span key={inv.id}>
          {i > 0 && ", "}
          <AppLink to={`/purchase-invoices/${inv.id}`} fallback="text">
            {inv.invoice_number}
          </AppLink>
        </span>
      ))}
    </span>
  );
}

/** "Nov 12, 2026 · Not paid yet · $500.00", or how many they are. */
function paymentNote(payment: VendorPayment): string {
  const [first, ...more] = payment.invoices;
  return [
    more.length > 0 ? tn("vendorPaid.nInvoices", payment.invoices.length, fmtNumber)
      : formatDate(first.invoice_date),
    paidWord(first), fmtMoney2(payment.total),
  ].join(" · ");
}

/** In the opened row: the invoices it paid, with Undo, or the one
 *  payment it may be, to look at. */
export function VendorInvoiceOfRow({ row, canSay }: {
  row: BankTransactionRow;
  /** May change the bank's answers and Purchases. */
  canSay: boolean;
}) {
  useT();
  const answer = useAnswer(row);
  const payment = row.vendor_payment;
  // Of several that fit, one alone would read as the answer.
  if (!payment || (row.vendor_choices ?? 0) > 1) return null;
  return (
    <div>
      <Invoices payment={payment} />
      <p className={styles.meta}>{paymentNote(payment)}</p>
      {row.answer === "vendor_invoice" && canSay && (
        <Button size="sm" tone="ghost" busy={answer.busy != null} disabled={answer.busy != null}
          onClick={() => { void answer.undo(payment.invoices.length); }}>
          {t("retMatch.undo")}
        </Button>
      )}
    </div>
  );
}

function BankLine({ row }: { row: Row }) {
  return (
    <p className={bank.modalLead}>
      {t("match.bankLine", { date: formatDate((row.bank_date || row.posted_at).slice(0, 10)) })}{" "}
      <strong>{row.description || "—"}</strong>{" "}
      <span className={bank.amountNeutral}>{fmtMoney2(Math.abs(row.amount_cents) / 100)}</span>
      <InfoTip text={t("vendorPaid.lead")} />
    </p>
  );
}

/** "Which invoice is it?": the payments that fit, or one vendor's
 *  invoices to tick until they come to the bank's amount. */
export function VendorInvoiceModal({ row, onClose }: { row: Row; onClose: () => void }) {
  useT();
  const qc = useQueryClient();
  const refresh = useRefreshBank();
  const query = useVendorPayments(row.id);
  const [error, setError] = useState<string | null>(null);
  // From what fits to the list, never back: nothing ticked is lost when
  // an invoice starts to fit meanwhile.
  const [picking, setPicking] = useState(false);
  // What fitted the last time the popup was open may have changed.
  const choices = query.isFetchedAfterMount ? query.data?.choices : undefined;
  if (!picking && choices?.length === 0) setPicking(true);
  const answer = useAnswer(row, {
    onSaved: onClose,
    // The page behind is read again on closing: the row may leave it, and
    // this popup with it, before anybody read why.
    onRefused: (why) => {
      setError(why);
      void qc.invalidateQueries({ queryKey: ["bank", "vendor-invoices"] });
    },
  });
  const busy = answer.busy != null;
  // All that fits is one vendor's: the list to tick opens on that one.
  const vendors = new Set(choices?.map((p) => p.vendor_id));
  const likely = choices && vendors.size === 1 ? String(choices[0].vendor_id) : "";

  function close() {
    if (error) void refresh();
    onClose();
  }

  let body: ReactNode;
  if (picking) {
    body = <PickInvoices row={row} likely={likely} answer={answer} onClose={close} />;
  } else if (query.isError) {
    body = (
      <ErrorState
        message={apiErrorMessage(query.error, t("inv.loadFailed"))}
        onRetry={() => { void query.refetch(); }}
      />
    );
  } else if (!choices) {
    body = <Loading />;
  } else {
    body = (
      <>
        <ul className={bank.candidateList}>
          {choices.map((payment) => {
            const key = payment.invoices.map((inv) => inv.id).join(",");
            return (
              <li key={key} className={bank.candidate}>
                <div>
                  <Invoices payment={payment} />
                  {payment.same_check && <>{" "}<Pill tone="accent">{t("match.sameCheck")}</Pill></>}
                  <div className={bank.candidateMeta}>{paymentNote(payment)}</div>
                </div>
                <Button size="sm" busy={answer.busy === key} disabled={busy}
                  onClick={() => { void answer.join(key, payment.invoices); }}>
                  {tn("vendorPaid.yes", payment.invoices.length, fmtNumber)}
                </Button>
              </li>
            );
          })}
        </ul>
        <ModalActions>
          <Button tone="secondary" disabled={busy} onClick={close}>{t("common.cancel")}</Button>
          <Button tone="secondary" busy={answer.busy === "no"} disabled={busy}
            onClick={() => {
              void answer.refuse(choices.flatMap((p) => p.invoices).length);
            }}>
            {t("match.noneOfThese")}
          </Button>
          <Button tone="secondary" disabled={busy} onClick={() => setPicking(true)}>
            {t("vendorPaid.other")}
          </Button>
        </ModalActions>
      </>
    );
  }
  return (
    <Modal open onClose={close} size="lg" title={t("vendorPaid.which")} disabled={busy}>
      <BankLine row={row} />
      {error && <Alert tone="error">{error}</Alert>}
      {body}
    </Modal>
  );
}

function PickInvoices({ row, likely, answer, onClose }: {
  row: Row;
  /** The vendor it opens on; "" = none yet. */
  likely: string;
  answer: ReturnType<typeof useAnswer>;
  onClose: () => void;
}) {
  const vendors = useVendors(true);
  const known = vendors.data?.vendors ?? [];
  const [picked, setPicked] = useState(likely);
  const vendorId = picked || (known.length === 1 ? String(known[0].id) : "");
  const list = useVendorInvoicesToPick(row.id, Number(vendorId) || null);
  // By id: the list may be read again while somebody ticks.
  const [ticks, setTicks] = useState<ReadonlySet<number>>(new Set());
  const rows = list.data?.invoices ?? [];
  const all = list.data?.total ?? 0;
  const ticked = rows.filter((inv) => ticks.has(inv.id));
  const total = cents(ticked.reduce((sum, inv) => sum + inv.total, 0));
  const wanted = -row.amount_cents / 100;
  const off = Math.round((wanted - total) * 100);
  const busy = answer.busy != null;

  let body: ReactNode = null;
  if (vendors.isError || list.isError) {
    const failed = vendors.isError ? vendors : list;
    body = (
      <ErrorState
        message={apiErrorMessage(failed.error, t("inv.loadFailed"))}
        onRetry={() => { void failed.refetch(); }}
      />
    );
  } else if (!vendors.data || list.isLoading) {
    body = <Loading />;
  } else if (known.length === 0) {
    body = <NothingToPick>{t("inv.none")}</NothingToPick>;
  } else if (vendorId && rows.length === 0) {
    body = (
      <NothingToPick>
        {t("vendorPaid.noneOfVendor")}<InfoTip text={t("vendorPaid.notListed")} />
      </NothingToPick>
    );
  } else if (vendorId) {
    body = (
      <>
        <InvoiceTicks
          rows={rows} isTicked={(inv) => ticks.has(inv.id)} note={paidWord}
          onTick={(inv, on) => setTicks((cur) => {
            const next = new Set(cur);
            if (on) next.add(inv.id); else next.delete(inv.id);
            return next;
          })}
        />
        {all > rows.length && (
          <p className={styles.meta}>
            {t("vendorPaid.nearest", { shown: fmtNumber(rows.length), all: fmtNumber(all) })}
          </p>
        )}
        <p className={styles.total} aria-live="polite">
          <span>
            {off === 0 || ticked.length === 0 ? t("vendorPaid.ticked")
              : t(off * wanted > 0 ? "vendorPaid.short" : "vendorPaid.over",
                { amount: fmtMoney2(Math.abs(off) / 100) })}
            <InfoTip text={t("vendorPaid.exact")} />
          </span>
          <strong className="ds-mono">
            {t("vendorPaid.sumOf", { ticked: fmtMoney2(total), bank: fmtMoney2(wanted) })}
          </strong>
        </p>
      </>
    );
  }
  return (
    <div className={styles.pick}>
      {known.length > 0 && (
        <Field label={t("inv.colVendor")} required>
          <Select
            autoFocus value={vendorId} disabled={busy}
            onChange={(e) => { setPicked(e.target.value); setTicks(new Set()); }}
          >
            <option value="" disabled>{t("common.selectPlaceholder")}</option>
            {known.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
          </Select>
        </Field>
      )}
      {body}
      <ModalActions>
        <Button tone="secondary" disabled={busy} onClick={onClose}>{t("common.cancel")}</Button>
        <Button busy={busy} disabled={busy || ticked.length === 0 || off !== 0}
          onClick={() => { void answer.join("yes", ticked); }}>
          {ticked.length > 0 ? tn("vendorPaid.yes", ticked.length, fmtNumber)
            : t("inv.tickOne")}
        </Button>
      </ModalActions>
    </div>
  );
}

/** No dead end: the invoice is entered, and the row finds it then. */
function NothingToPick({ children }: { children: ReactNode }) {
  return (
    <EmptyState
      title={children} body={t("vendorPaid.enterIt")}
      cta={<ButtonLink to="/purchase-invoices/new">{t("inv.add")}</ButtonLink>}
    />
  );
}
