import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  deleteFuelInvoice, fetchFuelInvoicesPage, saveFuelInvoice, useFuelGrades,
  useFuelInvoices, type FuelGrade, type FuelInvoice,
} from "../api/fuel";
import { apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { csvMoney } from "../lib/csv";
import { csvDate, formatDate, todayIso } from "../lib/datetime";
import { fmtMoney2, fmtQuantity } from "../lib/formatters";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Alert, Button, Card, ConfirmDialog, DataTable, DateInput, Field, InfoTip,
  Input, Modal, ModalActions, MoneyInput, PageHeader, PageShell, RowActions,
  useToast, type DataColumn,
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
  t: Translate, onEdit: (r: FuelInvoice) => void, onDelete: (r: FuelInvoice) => void,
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
      render: (r) => r.lines.map((l) => `${l.grade_name} ${gal(l.net_gallons)}`).join(", "),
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
      key: "actions", header: "", align: "right",
      render: (r) => (
        <RowActions actions={[
          { label: t("common.edit"), onClick: () => onEdit(r), perm: "day_close.update" },
          { label: t("common.delete"), onClick: () => onDelete(r), tone: "danger", perm: "day_close.update" },
        ]} />
      ),
    },
  ];
}

export default function FuelInvoices() {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const filters = useUrlFilterState({ q: "" }, { pageSizeKey: "fuel-invoices" });
  const query = { q: filters.params.q, page: filters.page, perPage: filters.perPage };
  const { data, isLoading, isError, error, refetch } = useFuelInvoices(query);
  const grades = useFuelGrades();
  const tanks = (grades.data?.grades ?? []).filter((g) => g.kind === "tank");
  const canEdit = canDo("day_close.update");
  const [editing, setEditing] = useState<FuelInvoice | "new" | null>(null);
  const [deleting, setDeleting] = useState<FuelInvoice | null>(null);
  const [busy, setBusy] = useState(false);

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["fuel", "invoices"] });
    // Delivered on the day follows the invoices.
    void qc.invalidateQueries({ queryKey: ["fuel", "day"] });
  }

  async function doDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await deleteFuelInvoice(deleting.id);
      toast({ message: t("fuel.inv.deleted"), tone: "success" });
      setDeleting(null);
      refresh();
    } catch (err) {
      toast({ message: apiErrorMessage(err, t("fuel.inv.deleteFailed")), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <PageShell>
      <PageCrumbs under="/fuel" current={t("fuel.tab.invoices")} />
      <PageHeader
        title={<>{navWord("Fuel")}<InfoTip text={t("fuel.inv.tip")} /></>}
        subtitle={t("fuel.inv.subtitle")}
        actions={canEdit ? (
          <Button onClick={() => setEditing("new")} disabled={tanks.length === 0}>
            {t("fuel.inv.add")}
          </Button>
        ) : undefined}
      />
      <FuelTabs />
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
          columns={columns(t, (r) => setEditing(r), (r) => setDeleting(r))}
          rows={data?.rows}
          rowKey={(r) => r.id}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          emptyTitle={filters.params.q ? t("fuel.inv.noMatches") : t("fuel.inv.empty")}
          emptyBody={filters.params.q ? undefined : t("fuel.inv.emptyBody")}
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
      {editing != null && (
        <InvoiceModal
          row={editing === "new" ? null : editing}
          tanks={tanks}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); refresh(); }}
        />
      )}
      <ConfirmDialog
        open={deleting != null}
        title={t("fuel.inv.deleteTitle", { number: deleting?.invoice_no || formatDate(deleting?.invoice_date ?? "") })}
        message={t("fuel.inv.deleteBody")}
        confirmLabel={t("common.delete")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void doDelete(); }}
        onCancel={() => setDeleting(null)}
      />
    </PageShell>
  );
}

type LineDraft = { gallons: string; amount: number };

function InvoiceModal({ row, tanks, onClose, onSaved }: {
  row: FuelInvoice | null;
  tanks: FuelGrade[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useT();
  const toast = useToast();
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
    if (filled.length === 0) {
      setError(t("fuel.inv.needLine"));
      return;
    }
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
      setError(apiErrorMessage(err, t("fuel.inv.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={row ? t("fuel.inv.editTitle") : t("fuel.inv.add")} size="lg">
      <form onSubmit={onSubmit} className={styles.form} noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <div className={styles.head}>
          <Field label={t("fuel.inv.date")} required>
            <DateInput value={date} disabled={busy} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label={t("fuel.inv.payee")}>
            <Input value={payee} maxLength={80} disabled={busy} onChange={(e) => setPayee(e.target.value)} />
          </Field>
          <Field label={t("fuel.inv.number")}>
            <Input value={number} maxLength={40} disabled={busy} onChange={(e) => setNumber(e.target.value)} />
          </Field>
          <Field label={t("fuel.inv.bol")}>
            <Input value={bol} maxLength={40} disabled={busy} onChange={(e) => setBol(e.target.value)} />
          </Field>
        </div>
        <div className={styles.lines}>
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
                  value={d.gallons} disabled={busy}
                  onChange={(e) => setLines({ ...lines, [g.id]: { ...d, gallons: e.target.value } })}
                />
                <MoneyInput
                  aria-label={t("fuel.inv.amountFor", { grade: g.name })}
                  value={d.amount} disabled={busy} fullWidth dense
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
          <Button tone="secondary" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          <Button type="submit" busy={busy}>{t("common.save")}</Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
