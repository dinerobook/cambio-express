import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  addFuelFee, createFuelPayment, deleteFuelFee, deleteFuelPayment,
  setFuelCardFee, useFuelOpen, useFuelPayments,
  type FuelCardRow, type FuelOpen, type FuelOwnFee, type FuelPayment,
} from "../api/fuel";
import type { FuelInvoice } from "../api/fuel";
import { ApiError, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { formatDate, isIsoDay, todayIso } from "../lib/datetime";
import { fmtMoney2, fmtNumber, fmtQuantity } from "../lib/formatters";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Alert, Button, ButtonLink, Card, Checkbox, ConfirmDialog, DataTable, DateInput, EmptyState, Field,
  InfoTip, Input, KpiCard, KpiGrid, Modal, ModalActions, MoneyInput,
  PageHeader, PageShell, RowActions, Section, useToast, type DataColumn,
} from "../components/ui";
import { FuelTabs } from "../components/FuelTabs";
import { PageCrumbs } from "../components/PageCrumbs";
import { navWord } from "../i18n/navWords";
import { t, tn, useT } from "../i18n";
import styles from "./FuelPayments.module.css";

// The fuel book's Payments tab (owner, 2026-12-15): what the store owes
// the jobber. The jobber holds every card the store takes, inside and
// at the pump, and sets it against the fuel invoices:
//   due = unpaid invoices − card money (gross − fee) + fees of their own
// A payment ticks what it settles. Rules:
// `api/Modules/Fuel/Services/payments.py`.

const money = (cents: number) => fmtMoney2(cents / 100);
const cardKey = (r: FuelCardRow) => `${r.day}:${r.code}`;
/** A card row by the name the store gave its payment number. */
const cardLabel = (r: FuelCardRow) => (r.name
  ? t("fuel.pay.cardNamed", { name: r.name, code: r.code })
  : t("fuel.pay.number", { code: r.code }));

/** What a payment settled: only the kinds it holds. */
const settledWords = (p: FuelPayment) => [
  p.invoice_count > 0 && tn("fuel.pay.invoiceCount", p.invoice_count, fmtNumber),
  p.card_count > 0 && tn("fuel.pay.cardCount", p.card_count, fmtNumber),
  p.fee_count > 0 && tn("fuel.pay.feeCount", p.fee_count, fmtNumber),
].filter(Boolean).join(", ") || "—";

export default function FuelPayments() {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const open = useFuelOpen();
  const filters = useUrlFilterState({}, { pageSizeKey: "fuel-payments" });
  const made = useFuelPayments({ page: filters.page, perPage: filters.perPage });
  const canEdit = canDo("day_close.update");
  const [paying, setPaying] = useState(false);
  const [feeFor, setFeeFor] = useState<FuelCardRow | null>(null);
  const [addingFee, setAddingFee] = useState(false);
  const [undoing, setUndoing] = useState<FuelPayment | null>(null);
  const [removingFee, setRemovingFee] = useState<FuelOwnFee | null>(null);
  const [busy, setBusy] = useState(false);

  // A change answers with the open items; the page reads them again.
  function refreshOpen() {
    void qc.invalidateQueries({ queryKey: ["fuel", "payments"] });
    // Card fees are an expense on the Retail P&L.
    void qc.invalidateQueries({ queryKey: ["retail-pl"] });
  }

  async function removeFee() {
    if (!removingFee) return;
    setBusy(true);
    try {
      await deleteFuelFee(removingFee.id);
      setRemovingFee(null);
      refreshOpen();
      toast({ message: t("fuel.pay.feeDeleted"), tone: "success" });
    } catch (err) {
      toast({ message: apiErrorMessage(err, t("fuel.pay.saveFailed")), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  async function undo() {
    if (!undoing) return;
    setBusy(true);
    try {
      await deleteFuelPayment(undoing.id);
      setUndoing(null);
      void qc.invalidateQueries({ queryKey: ["fuel"] });
      toast({ message: t("fuel.pay.undone"), tone: "success" });
    } catch (err) {
      toast({ message: apiErrorMessage(err, t("fuel.pay.saveFailed")), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  const data = open.data;
  const invoiceCols: DataColumn<FuelInvoice>[] = [
    { key: "date", header: t("fuel.inv.date"), render: (r) => <span className="ds-mono">{formatDate(r.invoice_date)}</span> },
    { key: "payee", header: t("fuel.inv.payee"), render: (r) => r.payee || "—" },
    { key: "number", header: t("fuel.inv.number"), render: (r) => <span className="ds-mono">{r.invoice_no || "—"}</span> },
    { key: "gallons", header: t("fuel.inv.gallons"), align: "right", render: (r) => <span className="ds-mono">{fmtQuantity(r.gallons)}</span> },
    { key: "total", header: t("fuel.inv.total"), align: "right", render: (r) => <span className="ds-mono">{money(r.total_cents)}</span> },
  ];
  const cardCols: DataColumn<FuelCardRow>[] = [
    { key: "day", header: t("fuel.pay.day"), render: (r) => <span className="ds-mono">{formatDate(r.day)}</span> },
    { key: "card", header: t("fuel.pay.card"), render: (r) => (
      <span className={styles.cardCell}>
        <span>{cardLabel(r)}</span>
        {r.fee_locked && <span className={styles.sub}>{t("fuel.pay.addedLater")}</span>}
      </span>
    ) },
    { key: "gross", header: t("fuel.pay.gross"), align: "right", render: (r) => <span className="ds-mono">{money(r.gross_cents)}</span> },
    { key: "fee", header: t("fuel.pay.fee"), align: "right", render: (r) => <span className="ds-mono">{money(r.fee_cents)}</span> },
    { key: "net", header: t("fuel.pay.net"), align: "right", render: (r) => <span className="ds-mono">{money(r.net_cents)}</span> },
  ];
  const feeCols: DataColumn<FuelOwnFee>[] = [
    { key: "day", header: t("fuel.pay.day"), render: (r) => <span className="ds-mono">{formatDate(r.day)}</span> },
    { key: "note", header: t("fuel.pay.note"), render: (r) => r.note || "—" },
    { key: "fee", header: t("fuel.pay.fee"), align: "right", render: (r) => <span className="ds-mono">{money(r.fee_cents)}</span> },
    {
      key: "actions", header: "", align: "right",
      render: (r) => (
        <RowActions actions={[
          { label: t("common.delete"), onClick: () => setRemovingFee(r), tone: "danger", perm: "day_close.update" },
        ]} />
      ),
    },
  ];
  const paymentCols: DataColumn<FuelPayment>[] = [
    { key: "date", header: t("fuel.pay.payDate"), render: (r) => <span className="ds-mono">{formatDate(r.pay_date)}</span> },
    { key: "payee", header: t("fuel.inv.payee"), render: (r) => r.payee || "—" },
    { key: "ref", header: t("fuel.pay.ref"), render: (r) => <span className="ds-mono">{r.ref_no || "—"}</span> },
    { key: "bank", header: t("fuel.pay.bank"), render: (r) => r.bank || "—" },
    {
      key: "settled", header: t("fuel.pay.settled"),
      render: settledWords,
    },
    { key: "amount", header: t("fuel.pay.amount"), align: "right", render: (r) => <span className="ds-mono">{money(r.amount_cents)}</span> },
    {
      key: "actions", header: "", align: "right",
      render: (r) => (
        <RowActions actions={[
          { label: t("fuel.pay.undo"), onClick: () => setUndoing(r), tone: "danger", perm: "day_close.update" },
        ]} />
      ),
    },
  ];

  const nothingOpen = !!data
    && data.invoices.length + data.cards.length + data.fees.length === 0;
  // The fuel book switched off for this store answers 404: say so,
  // like the Day and Grades tabs, instead of "could not load".
  const off = open.error instanceof ApiError && open.error.status === 404;

  return (
    <PageShell>
      <PageCrumbs under="/fuel" current={t("fuel.tab.payments")} />
      <PageHeader
        title={<>{navWord("Fuel")}<InfoTip text={t("fuel.pay.tip")} /></>}
        actions={canEdit ? (
          <Button
            onClick={() => setPaying(true)} disabled={!data || nothingOpen}
            title={nothingOpen ? t("fuel.pay.nothingOpen") : undefined}
          >
            {t("fuel.pay.record")}
          </Button>
        ) : undefined}
      />
      <FuelTabs />
      {off ? (
        <Card><EmptyState title={t("fuel.off.title")} body={t("fuel.off.body")} /></Card>
      ) : (<>
      {data && (
        <KpiGrid>
          <KpiCard label={t("fuel.pay.unpaidInvoices")} value={money(data.invoices_cents)} />
          <KpiCard label={t("fuel.pay.cardMoney")} value={money(data.cards_cents)} sub={t("fuel.pay.cardMoneySub")} />
          <KpiCard label={t("fuel.pay.fees")} value={money(data.fees_cents)} />
          <KpiCard
            label={t("fuel.pay.due")} value={money(data.due_cents)} colorValue
            tone={data.due_cents > 0 ? "warning" : "positive"}
            sub={data.due_cents < 0 ? t("fuel.pay.dueOwedToStore") : t("fuel.pay.dueSub")}
          />
        </KpiGrid>
      )}
      <Section title={t("fuel.pay.unpaidInvoices")}>
        <Card>
          <DataTable
            columns={invoiceCols} rows={data?.invoices} rowKey={(r) => r.id}
            isLoading={open.isLoading} isError={open.isError} error={open.error}
            onRetry={() => { void open.refetch(); }}
            emptyTitle={t("fuel.pay.noInvoices")}
          />
        </Card>
      </Section>
      <Section title={t("fuel.pay.cardMoney")}>
        <Card>
          <DataTable
            columns={cardCols} rows={data?.cards} rowKey={cardKey}
            // The row opens its fee (UI-STANDARDS §7 "Opening a row").
            onRowClick={canEdit ? (r) => setFeeFor(r) : undefined}
            rowLabel={(r) => t("fuel.pay.setFeeFor", { day: formatDate(r.day), card: cardLabel(r) })}
            isLoading={open.isLoading} isError={open.isError} error={open.error}
            onRetry={() => { void open.refetch(); }}
            emptyTitle={t("fuel.pay.noCards")}
            // Say where to place the payment numbers, one click away.
            emptyBody={(
              <>
                <span>{t("fuel.pay.noCardsBody")}</span>
                {canEdit && (
                  <span className={styles.emptyCta}>
                    <ButtonLink to="/account/chart-of-accounts?tab=payments" tone="secondary" size="sm">
                      {t("fuel.pay.placeTypes")}
                    </ButtonLink>
                  </span>
                )}
              </>
            )}
          />
        </Card>
      </Section>
      <Section
        title={t("fuel.pay.fees")}
        actions={canEdit ? (
          <Button tone="secondary" size="sm" onClick={() => setAddingFee(true)}>{t("fuel.pay.addFee")}</Button>
        ) : undefined}
      >
        <Card>
          <DataTable
            columns={feeCols} rows={data?.fees} rowKey={(r) => r.id}
            isLoading={open.isLoading} isError={open.isError} error={open.error}
            onRetry={() => { void open.refetch(); }}
            emptyTitle={t("fuel.pay.noFees")}
          />
        </Card>
      </Section>
      <Section title={t("fuel.pay.made")}>
        <Card>
          <DataTable
            columns={paymentCols} rows={made.data?.rows} rowKey={(r) => r.id}
            isLoading={made.isLoading} isError={made.isError} error={made.error}
            onRetry={() => { void made.refetch(); }}
            emptyTitle={t("fuel.pay.noPayments")}
            page={made.data && {
              page: made.data.page, totalPages: made.data.total_pages, total: made.data.total,
              onPage: filters.setPage,
              perPage: filters.perPage, onPerPage: filters.setPerPage,
            }}
          />
        </Card>
      </Section>
      </>)}

      {paying && data && (
        <PayModal
          open={data}
          onStale={refreshOpen}
          onClose={() => setPaying(false)}
          onSaved={() => {
            setPaying(false);
            void qc.invalidateQueries({ queryKey: ["fuel"] });
          }}
        />
      )}
      {feeFor && (
        <FeeModal
          title={t("fuel.pay.feeTitle", { day: formatDate(feeFor.day), card: cardLabel(feeFor) })}
          initial={feeFor.fee_cents / 100}
          locked={feeFor.fee_locked}
          onClose={() => setFeeFor(null)}
          onSave={async (cents) => {
            await setFuelCardFee({ day: feeFor.day, code: feeFor.code, fee_cents: cents });
            refreshOpen();
            setFeeFor(null);
          }}
        />
      )}
      {addingFee && (
        <FeeModal
          title={t("fuel.pay.addFee")}
          withDay
          initial={0}
          onClose={() => setAddingFee(false)}
          onSave={async (cents, day, note) => {
            await addFuelFee({ day: day ?? todayIso(), fee_cents: cents, note: note ?? "" });
            refreshOpen();
            setAddingFee(false);
          }}
        />
      )}
      <ConfirmDialog
        open={removingFee != null}
        title={t("fuel.pay.feeDeleteTitle", { amount: removingFee ? money(removingFee.fee_cents) : "" })}
        message={t("fuel.pay.feeDeleteBody")}
        confirmLabel={t("common.delete")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void removeFee(); }}
        onCancel={() => setRemovingFee(null)}
      />
      <ConfirmDialog
        open={undoing != null}
        title={t("fuel.pay.undoTitle", { amount: undoing ? money(undoing.amount_cents) : "" })}
        message={t("fuel.pay.undoBody")}
        confirmLabel={t("fuel.pay.undo")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void undo(); }}
        onCancel={() => setUndoing(null)}
      />
    </PageShell>
  );
}

function FeeModal({ title, initial, withDay = false, locked = false, onClose, onSave }: {
  title: string;
  initial: number;
  withDay?: boolean;
  /** Its fee went with a payment already made: say so, ask nothing. */
  locked?: boolean;
  onClose: () => void;
  onSave: (cents: number, day?: string, note?: string) => Promise<void>;
}) {
  const t = useT();
  const toast = useToast();
  const [amount, setAmount] = useState(initial);
  const [day, setDay] = useState(todayIso());
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (withDay && !(amount > 0)) { setError(t("fuel.server.feeAmount")); return; }
    if (withDay && !isIsoDay(day)) { setError(t("fuel.pickDate")); return; }
    setBusy(true);
    setError(null);
    try {
      await onSave(Math.round(amount * 100), withDay ? day : undefined, withDay ? note : undefined);
      toast({ message: t("fuel.pay.feeSaved"), tone: "success" });
    } catch (err) {
      setError(apiErrorMessage(err, t("fuel.pay.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  if (locked) {
    return (
      <Modal open onClose={onClose} title={title}>
        <div className={styles.form}>
          <Alert tone="info">{t("fuel.pay.feeLocked")}</Alert>
          <ModalActions>
            <Button onClick={onClose}>{t("common.close")}</Button>
          </ModalActions>
        </div>
      </Modal>
    );
  }

  return (
    <Modal open onClose={onClose} title={title} disabled={busy}>
      <form onSubmit={onSubmit} className={styles.form} noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        {withDay && (
          <Field label={t("fuel.pay.day")} required>
            <DateInput value={day} disabled={busy} onChange={(e) => setDay(e.target.value)} />
          </Field>
        )}
        <MoneyInput label={t("fuel.pay.fee")} value={amount} disabled={busy} onChange={setAmount} />
        {withDay && (
          <Field label={t("fuel.pay.note")}>
            <Input value={note} maxLength={80} disabled={busy} onChange={(e) => setNote(e.target.value)} />
          </Field>
        )}
        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          <Button type="submit" busy={busy}>{t("common.save")}</Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

function PayModal({ open, onStale, onClose, onSaved }: {
  open: FuelOpen;
  /** What is open changed while this was up: read it again. */
  onStale: () => void;
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const [date, setDate] = useState(todayIso());
  const [payee, setPayee] = useState("");
  const [ref, setRef] = useState("");
  const [bank, setBank] = useState("");
  const [invoices, setInvoices] = useState<Set<number>>(new Set());
  const [cards, setCards] = useState<Set<string>>(new Set());
  const [fees, setFees] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggle = <K,>(set: Set<K>, key: K, apply: (s: Set<K>) => void) => {
    const next = new Set(set);
    if (next.has(key)) next.delete(key); else next.add(key);
    apply(next);
  };
  // A month of card rows is ~120 ticks: one button ticks a section.
  const tickAll = <K,>(set: Set<K>, keys: K[], apply: (s: Set<K>) => void) => {
    const all = keys.length > 0 && keys.every((k) => set.has(k));
    return (
      <Button
        tone="secondary" size="sm" type="button" disabled={busy}
        onClick={() => apply(all ? new Set<K>() : new Set(keys))}
      >
        {all ? t("fuel.pay.untickAll") : t("fuel.pay.tickAll")}
      </Button>
    );
  };
  const amount = open.invoices.filter((i) => invoices.has(i.id)).reduce((s, i) => s + i.total_cents, 0)
    - open.cards.filter((c) => cards.has(cardKey(c))).reduce((s, c) => s + c.net_cents, 0)
    + open.fees.filter((f) => fees.has(f.id)).reduce((s, f) => s + f.fee_cents, 0);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const ticked = {
      invoice_ids: open.invoices.filter((i) => invoices.has(i.id)).map((i) => i.id),
      cards: open.cards.filter((c) => cards.has(cardKey(c))).map((c) => ({ day: c.day, code: c.code })),
      fee_ids: open.fees.filter((f) => fees.has(f.id)).map((f) => f.id),
    };
    if (ticked.invoice_ids.length + ticked.cards.length + ticked.fee_ids.length === 0) {
      setError(t("fuel.pay.tickSomething"));
      return;
    }
    if (!isIsoDay(date)) { setError(t("fuel.pickDate")); return; }
    setBusy(true);
    setError(null);
    try {
      await createFuelPayment({
        pay_date: date, payee: payee.trim(), ref_no: ref.trim(), bank: bank.trim(),
        ...ticked, amount_cents: amount,
      });
      toast({ message: t("fuel.pay.saved"), tone: "success" });
      onSaved();
    } catch (err) {
      onStale();
      setError(apiErrorMessage(err, t("fuel.pay.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={t("fuel.pay.record")} size="lg" disabled={busy}>
      <form onSubmit={onSubmit} className={styles.form} noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <div className={styles.head}>
          <Field label={t("fuel.pay.payDate")} required>
            <DateInput value={date} disabled={busy} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label={t("fuel.inv.payee")}>
            <Input value={payee} maxLength={80} disabled={busy} onChange={(e) => setPayee(e.target.value)} />
          </Field>
          <Field label={t("fuel.pay.ref")}>
            <Input value={ref} maxLength={40} disabled={busy} onChange={(e) => setRef(e.target.value)} />
          </Field>
          <Field label={t("fuel.pay.bank")}>
            <Input value={bank} maxLength={80} disabled={busy} onChange={(e) => setBank(e.target.value)} />
          </Field>
        </div>
        <div className={styles.pick}>
          <div className={styles.pickHead}>
            <h3 className={styles.pickTitle}>{t("fuel.pay.unpaidInvoices")}</h3>
            {open.invoices.length > 1 && tickAll(invoices, open.invoices.map((i) => i.id), setInvoices)}
          </div>
          {open.invoices.length === 0 && <p className={styles.none}>{t("fuel.pay.noInvoices")}</p>}
          {open.invoices.map((i) => (
            <Checkbox key={i.id} checked={invoices.has(i.id)} disabled={busy}
              onChange={() => toggle(invoices, i.id, setInvoices)}>
              {t("fuel.pay.pickInvoice", {
                date: formatDate(i.invoice_date), number: i.invoice_no || "—", amount: money(i.total_cents),
              })}
            </Checkbox>
          ))}
          <div className={styles.pickHead}>
            <h3 className={styles.pickTitle}>{t("fuel.pay.cardMoney")}</h3>
            {open.cards.length > 1 && tickAll(cards, open.cards.map(cardKey), setCards)}
          </div>
          {open.cards.length === 0 && <p className={styles.none}>{t("fuel.pay.noCards")}</p>}
          {open.cards.map((c) => (
            <Checkbox key={cardKey(c)} checked={cards.has(cardKey(c))} disabled={busy}
              onChange={() => toggle(cards, cardKey(c), setCards)}>
              {t("fuel.pay.pickCard", {
                date: formatDate(c.day), card: cardLabel(c), amount: money(c.net_cents),
              })}
            </Checkbox>
          ))}
          {open.fees.length > 0 && (
            <div className={styles.pickHead}>
              <h3 className={styles.pickTitle}>{t("fuel.pay.fees")}</h3>
              {open.fees.length > 1 && tickAll(fees, open.fees.map((f) => f.id), setFees)}
            </div>
          )}
          {open.fees.map((f) => (
            <Checkbox key={f.id} checked={fees.has(f.id)} disabled={busy}
              onChange={() => toggle(fees, f.id, setFees)}>
              {t("fuel.pay.pickFee", { date: formatDate(f.day), note: f.note || "—", amount: money(f.fee_cents) })}
            </Checkbox>
          ))}
        </div>
        <p className={styles.total}>{t("fuel.pay.amountIs", { amount: money(amount) })}</p>
        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          <Button type="submit" busy={busy}>{t("common.save")}</Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
