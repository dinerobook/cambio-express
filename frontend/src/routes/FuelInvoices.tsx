import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  deleteFuelInvoice, fetchFuelInvoicesPage, readAgainWhenOpened,
  saveFuelInvoice, useFuelGrades, useFuelInvoices, type FuelGrade,
  type FuelInvoice,
} from "../api/fuel";
import { ApiError, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { csvMoney } from "../lib/csv";
import { csvDate, formatDate, isIsoDay, todayIso } from "../lib/datetime";
import { fmtMoney2, fmtQuantity } from "../lib/formatters";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Alert, Button, ButtonLink, Card, ConfirmDelete, DataTable, DateInput, EmptyState, ErrorState,
  Field, Input, Modal, ModalActions, MoneyInput, PageHeader, PageShell,
  Pill, RowActions, useToast, type DataColumn,
} from "../components/ui";
import { FuelTabs } from "../components/FuelTabs";
import { PageCrumbs } from "../components/PageCrumbs";
import { navWord } from "../i18n/navWords";
import { useT, type Translate } from "../i18n";
import styles from "./FuelInvoices.module.css";

// The fuel book's Invoices tab (owner, 2026-12-15): the jobber's
// invoices, typed per tank grade (net gallons, the line's amount — the
// total, no fee breakdown). An invoice's gallons are the day's
// Delivered on the Fuel book unless somebody typed another number
// there. Rules: `api/Modules/Fuel/Services/invoices.py`.

const gal = fmtQuantity;

function columns(
  t: Translate, onDelete: (r: FuelInvoice) => void,
): DataColumn<FuelInvoice>[] {
  return [
    {
      key: "date", header: t("fuel.inv.date"),
      render: (r) => <span className="ds-mono">{formatDate(r.invoice_date)}</span>,
      csv: (r) => csvDate(r.invoice_date),
    },
    { key: "payee", header: t("fuel.inv.payee"), render: (r) => r.payee || "—", csv: (r) => r.payee },
    {
      key: "number", header: t("fuel.inv.number"),
      render: (r) => <span className="ds-mono">{r.invoice_no || "—"}</span>,
      csv: (r) => r.invoice_no,
    },
    {
      key: "grades", header: t("fuel.inv.grades"),
      render: (r) => r.lines.map((l) => t("fuel.inv.gradeGallons", {
        grade: l.grade_name, gallons: gal(l.net_gallons),
      })).join(", "),
      csv: (r) => r.lines.map((l) => `${l.grade_name} ${l.net_gallons}`).join("; "),
    },
    {
      key: "gallons", header: t("fuel.inv.gallons"), align: "right",
      render: (r) => <span className="ds-mono">{gal(r.gallons)}</span>,
      csv: (r) => r.gallons,
    },
    {
      key: "total", header: t("fuel.inv.total"), align: "right",
      render: (r) => <span className="ds-mono">{fmtMoney2(r.total_cents / 100)}</span>,
      csv: (r) => csvMoney(r.total_cents / 100),
    },
    {
      // A payment settled it: it can no longer change (delete the
      // payment first), so it says so instead of failing on Save.
      key: "paid", header: t("fuel.inv.status"),
      render: (r) => (r.paid
        ? <Pill tone="success">{t("fuel.inv.paid")}</Pill>
        : <Pill tone="neutral">{t("fuel.inv.unpaid")}</Pill>),
      csv: (r) => (r.paid ? t("fuel.inv.paid") : t("fuel.inv.unpaid")),
    },
    {
      key: "actions", header: "", align: "right",
      render: (r) => (r.paid ? null : (
        <RowActions actions={[
          { label: t("common.delete"), onClick: () => onDelete(r), tone: "danger", perm: "fuel_invoices.delete" },
        ]} />
      )),
    },
  ];
}

export default function FuelInvoices() {
  const t = useT();
  const qc = useQueryClient();
  const filters = useUrlFilterState({ q: "" }, { pageSizeKey: "fuel-invoices" });
  const query = { q: filters.params.q, page: filters.page, perPage: filters.perPage };
  const { data, isLoading, isError, error, refetch } = useFuelInvoices(query);
  const grades = useFuelGrades();
  const tanks = (grades.data?.grades ?? []).filter((g) => g.kind === "tank");
  const noTanks = grades.isSuccess && tanks.length === 0;
  const off = error instanceof ApiError && error.status === 404;
  const gradesFailed = grades.isError && !off;
  const [editing, setEditing] = useState<FuelInvoice | "new" | null>(null);
  const [deleting, setDeleting] = useState<FuelInvoice | null>(null);

  /** Open an invoice with its lines on the grades it was saved on. A
   *  list of grades read before the store's first save has other ids,
   *  and the boxes would open empty. */
  async function openInvoice(row: FuelInvoice) {
    const known = new Set(tanks.map((g) => g.id));
    if (
      row.lines.some((l) => !known.has(l.grade_id))
      // The page says so, with its Retry.
      && (await grades.refetch()).isError
    ) return;
    // Never over a popup somebody opened meanwhile.
    setEditing((now) => now ?? row);
  }

  function refresh() {
    // The day's Delivered and the Payments tab's unpaid invoices both
    // follow the invoices, and so does the fuel's cost on the P&L.
    void qc.invalidateQueries({ queryKey: ["fuel"] });
    void qc.invalidateQueries({ queryKey: ["retail-pl"] });
  }

  const add = (
    <Button perm="fuel_invoices.create" onClick={() => setEditing("new")}
      disabled={tanks.length === 0}
      title={noTanks ? t("fuel.inv.noTanksTitle") : undefined}>
      {t("fuel.inv.add")}
    </Button>
  );

  return (
    <PageShell>
      <PageCrumbs under="/fuel" current={t("fuel.tab.invoices")} />
      <PageHeader
        title={navWord("Fuel")} tip={t("fuel.inv.tip")} actions={add}
      />
      <FuelTabs />
      {off ? (
        <Card><EmptyState title={t("fuel.off.title")} body={t("fuel.off.body")} /></Card>
      ) : gradesFailed ? (
        <ErrorState
          message={apiErrorMessage(grades.error, t("fuel.grades.loadFailed"))}
          onRetry={() => { void grades.refetch(); }}
          busy={grades.isFetching}
        />
      ) : noTanks ? (
        // An invoice is typed per tank grade: say what to set up first
        // instead of a greyed-out Add button.
        <Card>
          <EmptyState
            title={t("fuel.inv.noTanksTitle")}
            body={t("fuel.inv.noTanksBody")}
            cta={(
              <ButtonLink to="/fuel/grades" perm="fuel_setup.update" tone="primary">
                {t("fuel.empty.cta")}
              </ButtonLink>
            )}
          />
        </Card>
      ) : (
      <Card>
        <DataTable
          toolbar={(
            <Field label={t("transfer.search")}>
              <Input
                type="search"
                value={filters.draft.q ?? filters.params.q}
                onChange={(e) => filters.debounced("q", e.target.value)}
                placeholder={t("fuel.inv.searchPlaceholder")}
              />
            </Field>
          )}
          columns={columns(t, (r) => setDeleting(r))}
          rows={data?.rows}
          rowKey={(r) => r.id}
          // The row opens the invoice (UI-STANDARDS §7 "Opening a row");
          // a paid one is settled: it opens to read.
          onRowClick={grades.isSuccess ? (r) => { void openInvoice(r); } : undefined}
          rowLabel={(r) => t("fuel.inv.openNamed", {
            number: r.invoice_no || formatDate(r.invoice_date),
          })}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          emptyTitle={filters.params.q ? t("fuel.inv.noMatches") : t("fuel.inv.empty")}
          emptyBody={filters.params.q ? undefined : t("fuel.inv.emptyBody")}
          emptyCta={!filters.params.q && add}
          page={data && {
            page: data.page, totalPages: data.total_pages, total: data.total,
            onPage: filters.setPage,
            perPage: filters.perPage, onPerPage: filters.setPerPage,
          }}
          exportCsv={{
            filename: "fuel-invoices",
            fetchPage: (page, perPage) => fetchFuelInvoicesPage({ q: filters.params.q, page, perPage }),
          }}
        />
      </Card>
      )}
      {editing != null && (
        <InvoiceModal
          row={editing === "new" ? null : editing}
          tanks={tanks}
          readOnly={editing !== "new" && (editing.paid || !canDo("fuel_invoices.update"))}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); refresh(); }}
        />
      )}
      <ConfirmDelete
        item={deleting}
        title={(i) => t("fuel.inv.deleteTitle", { number: i.invoice_no || formatDate(i.invoice_date) })}
        message={() => t("fuel.inv.deleteBody")}
        run={(i) => deleteFuelInvoice(i.id)}
        done={() => t("fuel.inv.deleted")}
        failed={t("fuel.inv.deleteFailed")}
        onDone={refresh}
        onClose={() => setDeleting(null)}
      />
    </PageShell>
  );
}

type LineDraft = { gallons: string; amount: number };

function InvoiceModal({ row, tanks: offered, readOnly, onClose, onSaved }: {
  row: FuelInvoice | null;
  tanks: FuelGrade[];
  readOnly: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  // The tanks as the popup opened: what is typed is kept by their ids.
  const [tanks] = useState(offered);
  const [date, setDate] = useState(row?.invoice_date ?? todayIso());
  const [payee, setPayee] = useState(row?.payee ?? "");
  const [number, setNumber] = useState(row?.invoice_no ?? "");
  const [bol, setBol] = useState(row?.bol_no ?? "");
  const [lines, setLines] = useState<Record<number, LineDraft>>(() => {
    const out: Record<number, LineDraft> = {};
    for (const g of tanks) {
      const l = row?.lines.find((x) => x.grade_id === g.id);
      out[g.id] = { gallons: l ? String(l.net_gallons) : "", amount: l ? l.amount_cents / 100 : 0 };
    }
    return out;
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const filled = tanks
    .map((g) => ({ g, d: lines[g.id] }))
    .filter(({ d }) => d && Number(d.gallons) > 0);
  const total = filled.reduce((s, { d }) => s + d.amount, 0);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const noGallons = tanks.find((g) => (
      lines[g.id].amount !== 0 || lines[g.id].gallons.trim() !== ""
    ) && !(Number(lines[g.id].gallons) > 0));
    if (noGallons) {
      // It would be left out of the invoice without a word.
      setError(t("fuel.inv.needGallons", { grade: noGallons.name }));
      return;
    }
    if (filled.length === 0) {
      setError(t("fuel.inv.needLine"));
      return;
    }
    if (!isIsoDay(date)) { setError(t("fuel.pickDate")); return; }
    setBusy(true);
    setError(null);
    try {
      await saveFuelInvoice(row?.id ?? null, {
        invoice_date: date, payee: payee.trim(), invoice_no: number.trim(), bol_no: bol.trim(),
        lines: filled.map(({ g, d }) => ({
          grade_id: g.id, net_gallons: Number(d.gallons), amount_cents: Math.round(d.amount * 100),
        })),
      });
      toast({ message: t("fuel.inv.saved"), tone: "success" });
      onSaved();
    } catch (err) {
      readAgainWhenOpened(qc);
      setError(apiErrorMessage(err, t("fuel.inv.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose} size="lg" disabled={busy}
      title={readOnly
        ? t("fuel.inv.viewTitle", { number: row?.invoice_no || formatDate(row?.invoice_date ?? "") })
        : row ? t("fuel.inv.editTitle") : t("fuel.inv.addTitle")}
    >
      <form onSubmit={onSubmit} className={styles.form} noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        {row?.paid && <Alert tone="info">{t("fuel.inv.paidNote")}</Alert>}
        <div className={styles.head}>
          <Field label={t("fuel.inv.date")} required>
            <DateInput value={date} disabled={busy || readOnly} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label={t("fuel.inv.payee")}>
            <Input value={payee} maxLength={80} disabled={busy || readOnly} onChange={(e) => setPayee(e.target.value)} />
          </Field>
          <Field label={t("fuel.inv.number")}>
            <Input value={number} maxLength={40} disabled={busy || readOnly} onChange={(e) => setNumber(e.target.value)} />
          </Field>
          <Field label={t("fuel.inv.bol")}>
            <Input value={bol} maxLength={40} disabled={busy || readOnly} onChange={(e) => setBol(e.target.value)} />
          </Field>
        </div>
        <div className={styles.lines}>
          {/* Column names over the boxes: a placeholder alone is gone
              once something is typed. */}
          <div className={`${styles.line} ${styles.lineHead}`} aria-hidden="true">
            <span>{t("fuel.inv.colGrade")}</span>
            <span>{t("fuel.inv.colNetGallons")}</span>
            <span>{t("fuel.inv.colAmount")}</span>
            <span />
          </div>
          {tanks.map((g) => {
            const d = lines[g.id];
            const gallons = Number(d.gallons);
            const perGal = gallons > 0 && d.amount > 0 ? d.amount / gallons : null;
            return (
              <div key={g.id} className={styles.line}>
                <span className={styles.grade}>{g.name}</span>
                <Input
                  type="number" step="0.001" inputMode="decimal"
                  aria-label={t("fuel.inv.gallonsFor", { grade: g.name })}
                  placeholder={t("fuel.inv.gallonsPlaceholder")}
                  value={d.gallons} disabled={busy || readOnly}
                  onChange={(e) => setLines({ ...lines, [g.id]: { ...d, gallons: e.target.value } })}
                />
                <MoneyInput
                  aria-label={t("fuel.inv.amountFor", { grade: g.name })}
                  value={d.amount} disabled={busy || readOnly} fullWidth dense
                  onChange={(v) => setLines({ ...lines, [g.id]: { ...d, amount: v } })}
                />
                <span className={styles.perGal}>
                  {perGal != null ? t("fuel.inv.perGallon", { amount: fmtMoney2(perGal) }) : ""}
                </span>
              </div>
            );
          })}
        </div>
        <p className={styles.total}>{t("fuel.inv.totalIs", { amount: fmtMoney2(total) })}</p>
        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>
            {readOnly ? t("common.close") : t("common.cancel")}
          </Button>
          {!readOnly && (
            <Button type="submit" busy={busy}>
              {t(row ? "common.save" : "fuel.inv.addTitle")}
            </Button>
          )}
        </ModalActions>
      </form>
    </Modal>
  );
}
