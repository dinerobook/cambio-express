import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import {
  deleteInvoice, fetchInvoicesPage, updateInvoice, useInvoices, useVendors,
  type InvoiceRow,
} from "../api/catalog";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { fmtMoney2 } from "../lib/formatters";
import { hasPermission } from "../lib/permissions";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Alert, Button, ButtonLink, Card, Checkbox, ConfirmDialog, DataTable, DateInput,
  Field, InfoTip, Input, Modal, ModalActions, PageHeader, PageShell, Pill,
  RowActions, Select, useToast, type DataColumn,
} from "../components/ui";
import styles from "./PurchaseInvoices.module.css";
import { csvDate, formatDate, todayIso } from "../lib/datetime";
import { csvMoney } from "../lib/csv";
import { PageCrumbs } from "../components/PageCrumbs";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";
import { apiErrorMessage } from "../lib/api";
import { useSessionStatus } from "../api/account";

// /app/purchase-invoices — vendor invoice log (P3-2). Key each
// paper invoice, optionally line-by-line with price-book links so
// costs flow back into the catalog. List here; entry/edit on the
// dedicated form page (lines don't fit a modal).

export default function PurchaseInvoices() {
  const t = useT();
  const canManage = hasPermission("purchases", "update");
  const canAdd = hasPermission("purchases", "create");
  // 300ms debounce + 2-char minimum via the shared URL-filter hook
  // (CLAUDE.md "Table search UX").
  const filters = useUrlFilterState({ q: "", vendor_id: "", status: "" }, {
    pageSizeKey: "purchase-invoices",
    defaultSort: { key: "date", direction: "desc" },
  });
  const listQuery = {
    q: filters.params.q,
    vendorId: filters.params.vendor_id,
    status: filters.params.status,
    sort: filters.sort?.key,
    dir: filters.sort?.direction,
  };
  const invoices = useInvoices({
    ...listQuery, page: filters.page, perPage: filters.perPage,
  });
  // Switched-off vendors too: their invoices are still here to filter.
  const vendors = useVendors(true);
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const navigate = useNavigate();
  // Deleting drops the invoice and its lines, so it goes through a
  // confirm (UI-STANDARDS §2) rather than straight from the row.
  const [pendingRemove, setPendingRemove] = useState<InvoiceRow | null>(null);
  const [removing, setRemoving] = useState(false);
  // "Mark paid" asks the day and whether the register's cash paid it.
  const [paying, setPaying] = useState<InvoiceRow | null>(null);

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["catalog", "invoices"] });
    void qc.invalidateQueries({ queryKey: ["catalog", "invoice"] });
    // The Retail P&L counts the store's purchase invoices.
    void qc.invalidateQueries({ queryKey: ["retail-pl"] });
  }

  async function reopen(inv: InvoiceRow) {
    try {
      await updateInvoice(inv.id, { status: "open" });
      refresh();
    } catch (err) {
      toastApiError(err, t("inv.updateFailed"));
    }
  }

  async function remove() {
    const inv = pendingRemove;
    if (!inv) return;
    setRemoving(true);
    try {
      await deleteInvoice(inv.id);
      setPendingRemove(null);
      refresh();
      toast({
        message: t("inv.deleted", { number: inv.invoice_number }),
        tone: "success",
      });
    } catch (err) {
      toastApiError(err, t("inv.deleteFailed"));
    } finally {
      setRemoving(false);
    }
  }

  const data = invoices.data;
  const columns: DataColumn<InvoiceRow>[] = [
    {
      key: "number", header: t("inv.colNumber"), sortKey: "number",
      render: (inv) => <span className={styles.mono}>{inv.invoice_number}</span>,
      csv: (inv) => inv.invoice_number,
    },
    { key: "vendor", header: t("inv.colVendor"), render: (inv) => inv.vendor_name, csv: (inv) => inv.vendor_name },
    {
      key: "date", header: t("inv.colDate"), sortKey: "date", sortFirst: "desc",
      render: (inv) => formatDate(inv.invoice_date),
      csv: (inv) => csvDate(inv.invoice_date),
    },
    {
      key: "due", header: t("inv.colDue"), sortKey: "due", sortFirst: "desc",
      render: (inv) => (inv.due_date ? formatDate(inv.due_date) : "—"),
      csv: (inv) => csvDate(inv.due_date),
    },
    {
      key: "total", header: t("inv.colTotal"), align: "right", sortKey: "total", sortFirst: "desc",
      render: (inv) => <span className={styles.mono}>{fmtMoney2(inv.total)}</span>,
      csv: (inv) => csvMoney(inv.total),
    },
    { key: "lines", header: t("inv.colLines"), align: "right", render: (inv) => inv.line_count,
      csv: (inv) => inv.line_count },
    {
      key: "status", header: t("common.status"), sortKey: "status",
      render: (inv) => (
        <Pill tone={inv.status === "paid" ? "success" : "warning"}>
          {inv.status === "paid"
            ? (inv.paid_on ? t("inv.paidOn", { date: formatDate(inv.paid_on) }) : t("inv.paidPill"))
            : t("inv.openPill")}
        </Pill>
      ),
      csv: (inv) => (inv.status === "paid" ? t("inv.paid") : t("inv.open")),
    },
    ...(canManage ? [{
      key: "actions", header: "", label: "", align: "right" as const,
      render: (inv: InvoiceRow) => (
        <RowActions
          title={inv.invoice_number}
          actions={[
            {
              label: inv.status === "paid" ? t("inv.reopen") : t("inv.markPaid"),
              tone: "primary",
              onClick: () => (inv.status === "paid" ? void reopen(inv) : setPaying(inv)),
            },
            {
              // The server asks the same right (Purchases has no
              // delete of its own: whoever may change an invoice).
              label: t("inv.delete"),
              tone: "danger",
              perm: "purchases.update",
              onClick: () => setPendingRemove(inv),
            },
          ]}
        />
      ),
    }] : []),
  ];
  return (
    <PageShell maxWidth="72rem">
      <PageCrumbs />
      <PageHeader
        title={
          <>
            {navWord("Purchases")}
            <InfoTip text={t("inv.tip")} />
          </>
        }
        actions={
          canAdd ? (
            <ButtonLink to="/purchase-invoices/new" tone="primary" size="sm">
              {t("inv.add")}
            </ButtonLink>
          ) : undefined
        }
      />
      <Card>
          <DataTable
            toolbar={(
              <>
                <Field label={t("posTx.search")}>
                  <Input
                    type="search"
                    placeholder={t("inv.searchPlaceholder")}
                    value={filters.draft.q ?? filters.params.q}
                    onChange={(e) => filters.debounced("q", e.target.value)}
                  />
                </Field>
                <Field label={t("inv.colVendor")}>
                  <Select
                    value={filters.params.vendor_id}
                    onChange={(e) => filters.setParam("vendor_id", e.target.value)}
                  >
                    <option value="">{t("inv.all")}</option>
                    {(vendors.data?.vendors ?? []).map((v) => (
                      <option key={v.id} value={v.id}>{v.name}</option>
                    ))}
                  </Select>
                </Field>
                <Field label={t("common.status")}>
                  <Select
                    value={filters.params.status}
                    onChange={(e) => filters.setParam("status", e.target.value)}
                  >
                    <option value="">{t("inv.all")}</option>
                    <option value="open">{t("inv.open")}</option>
                    <option value="paid">{t("inv.paid")}</option>
                  </Select>
                </Field>
              </>
            )}
            columns={columns}
            rows={data?.rows}
            rowKey={(inv) => inv.id}
            onRowClick={canManage ? (inv) => navigate(`/purchase-invoices/${inv.id}`) : undefined}
            rowLabel={(inv) => t("inv.openRow", { number: inv.invoice_number })}
            isLoading={invoices.isLoading}
            isError={invoices.isError}
            error={invoices.error}
            errorMessage={t("inv.loadFailed")}
            onRetry={() => { void invoices.refetch(); }}
            emptyTitle={
              filters.params.q || filters.params.vendor_id
              || filters.params.status
                ? t("inv.noMatch")
                : t("inv.none")
            }
            emptyBody={
              canAdd
                ? t("inv.emptyManage")
                : t("inv.emptyView")
            }
            sort={filters.sort}
            page={data && {
              page: data.page, totalPages: data.total_pages, total: data.total,
              onPage: filters.setPage,
              perPage: filters.perPage, onPerPage: filters.setPerPage,
            }}
            exportCsv={{
              filename: "purchase-invoices",
              fetchPage: (page, perPage) => fetchInvoicesPage({ ...listQuery, page, perPage }),
              extraColumns: [
                { header: t("inv.paidOnCsv"), csv: (inv) => csvDate(inv.paid_on) },
              ],
            }}
          />
      </Card>

      <Modal
        open={paying != null}
        title={t("inv.payTitle", { number: paying?.invoice_number ?? "" })}
        onClose={() => setPaying(null)}
      >
        {paying && (
          <MarkPaidForm
            invoice={paying}
            onClose={() => setPaying(null)}
            onDone={() => { setPaying(null); refresh(); }}
          />
        )}
      </Modal>

      <ConfirmDialog
        open={pendingRemove != null}
        title={t("inv.deleteTitle")}
        message={t("inv.deleteMessage", { number: pendingRemove?.invoice_number ?? "" })}
        confirmLabel={t("inv.delete")}
        confirmTone="danger"
        busy={removing}
        onConfirm={() => { void remove(); }}
        onCancel={() => setPendingRemove(null)}
      />
    </PageShell>
  );
}

/** The day it was paid, and whether the register's cash paid it: that
 *  money is on the Daily book's Purchases already, so the Retail P&L
 *  must count it once (the same question as on the invoice's form). */
function MarkPaidForm({ invoice, onClose, onDone }: {
  invoice: InvoiceRow;
  onClose: () => void;
  onDone: () => void;
}) {
  const t = useT();
  const features = useSessionStatus().data?.features;
  const dailyBook = features === undefined || features.includes("module_day_close");
  const [paidOn, setPaidOn] = useState(todayIso());
  const [fromRegister, setFromRegister] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await updateInvoice(invoice.id, {
        status: "paid", paid_on: paidOn, paid_from_register: fromRegister,
      });
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err, t("inv.updateFailed")));
      setBusy(false);
    }
  }

  return (
    <form className={styles.payForm} onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <p className={styles.payAmount}>
        {invoice.vendor_name} · <span className={styles.mono}>{fmtMoney2(invoice.total)}</span>
      </p>
      <Field label={t("invForm.paidOn")}>
        <DateInput value={paidOn} required onChange={(e) => setPaidOn(e.target.value)} />
      </Field>
      {dailyBook && (
        <Checkbox checked={fromRegister} onChange={setFromRegister}>
          {t("invForm.fromRegister")}
          <InfoTip text={t("invForm.fromRegisterTip")} />
        </Checkbox>
      )}
      {error && <Alert tone="error">{error}</Alert>}
      <ModalActions>
        <Button tone="secondary" type="button" onClick={onClose}>{t("common.cancel")}</Button>
        <Button type="submit" busy={busy} disabled={busy || !paidOn}>{t("inv.markPaid")}</Button>
      </ModalActions>
    </form>
  );
}
