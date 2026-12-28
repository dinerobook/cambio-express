import { useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";

import {
  deleteInvoice, fetchInvoicesPage, purchasesChanged, unpayInvoices,
  useInvoices, useUnpaidInvoices, useVendorsOwed,
  type InvoiceCounts, type InvoiceRow, type VendorOwed,
} from "../api/catalog";
import { PageCrumbs } from "../components/PageCrumbs";
import { PayVendor } from "../components/PayVendor";
import {
  Button, ButtonLink, Card, ConfirmDelete, DataTable, EmptyState, Field, Input,
  PageHeader, PageShell, Pill, RowActions, TabsBar, TabsButton, useToast,
  type DataColumn,
} from "../components/ui";
import { csvMoney } from "../lib/csv";
import { csvDate, formatDate } from "../lib/datetime";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { cents } from "../lib/itemPrice";
import { hasPermission } from "../lib/permissions";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import styles from "./PurchaseInvoices.module.css";
import { t, tn, tNodes, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";

// /app/purchase-invoices: every vendor invoice of the store. The tabs
// are the questions a person comes with: which ones nobody checked with
// the paper yet, what is still owed, and how the others were paid. An
// invoice is entered, changed and verified on its own page
// (routes/PurchaseInvoiceForm.tsx).

/** The URL's `tab` and the word on it; "" = all. */
const TABS: [tab: string, count: keyof InvoiceCounts, label: MessageKey][] = [
  ["", "all", "inv.all"],
  ["to_verify", "to_verify", "inv.toVerify"],
  ["not_paid", "not_paid", "inv.notPaid"],
  ["cash", "cash", "inv.cash"],
  ["check", "check", "inv.check"],
  ["bank", "bank", "inv.bank"],
];

/** Saved before its costs were typed: what is owed is not known yet. */
const hasNoTotal = (inv: InvoiceRow) =>
  inv.total === 0 && inv.paper_total == null && inv.verified_at == null;

/** "Not paid yet", "Check 1042". Before they were asked: "Paid". Free
 *  goods only: there is nothing to pay. */
function paidWord(inv: InvoiceRow): string {
  if (inv.status !== "paid") {
    return t(inv.total !== 0 ? "inv.notPaidYet"
      : hasNoTotal(inv) ? "inv.noTotalYet" : "inv.nothingToPay");
  }
  if (inv.paid_how === "check") {
    return inv.check_number ? t("inv.checkNumbered", { number: inv.check_number }) : t("inv.check");
  }
  return t(inv.paid_how === "cash" ? "inv.cash"
    : inv.paid_how === "bank" ? "inv.bank" : "inv.paid");
}

const isOwed = (inv: InvoiceRow) =>
  inv.status !== "paid" && (inv.total !== 0 || hasNoTotal(inv));

export default function PurchaseInvoices() {
  useT(); // re-render on a language switch
  const canManage = hasPermission("purchases", "update");
  const canAdd = hasPermission("purchases", "create");
  const canDelete = hasPermission("purchases", "delete");
  // 300ms debounce + 2-char minimum via the shared URL-filter hook.
  const filters = useUrlFilterState({ q: "", tab: "" }, {
    pageSizeKey: "purchase-invoices",
    defaultSort: { key: "date", direction: "desc" },
  });
  const tab = TABS.some(([key]) => key === filters.params.tab) ? filters.params.tab : "";
  const listQuery = {
    q: filters.params.q, tab,
    sort: filters.sort?.key, dir: filters.sort?.direction,
  };
  const invoices = useInvoices({
    ...listQuery, page: filters.page, perPage: filters.perPage,
  });
  // What is owed is read per vendor, the way it is paid. A search looks
  // for one invoice, so it lists them.
  const perVendor = tab === "not_paid" && !filters.params.q;
  const owed = useVendorsOwed(tab === "not_paid");
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const navigate = useNavigate();
  const { search: here } = useLocation();
  const [pendingRemove, setPendingRemove] = useState<InvoiceRow | null>(null);
  const [paying, setPaying] = useState<VendorOwed | null>(null);

  const data = invoices.data;
  // Saving brings the person back to the list they came from.
  const open = canManage
    ? (inv: InvoiceRow) => navigate(`/purchase-invoices/${inv.id}`, { state: { list: here } })
    : undefined;

  async function takeBack(ids: number[]) {
    try {
      await unpayInvoices(ids);
      purchasesChanged(qc);
    } catch (err) {
      toastApiError(err, t("inv.updateFailed"));
    }
  }

  const columns: DataColumn<InvoiceRow>[] = [
    {
      key: "vendor", header: t("inv.colVendor"), sortKey: "vendor",
      render: (inv) => (
        <>
          <strong className={styles.vendor}>{inv.vendor_name}</strong>
          <span className={styles.small}>{inv.invoice_number}</span>
        </>
      ),
      csv: (inv) => inv.vendor_name,
    },
    {
      key: "date", header: t("inv.colDate"), sortKey: "date", sortFirst: "desc",
      render: (inv) => formatDate(inv.invoice_date),
      csv: (inv) => csvDate(inv.invoice_date),
    },
    {
      key: "paid", header: t("inv.paid"),
      render: (inv) => (
        <>
          <Pill tone={isOwed(inv) ? "warning" : inv.status === "paid" ? "info" : "neutral"}>
            {paidWord(inv)}
          </Pill>
          {isOwed(inv) && inv.due_date && (
            <span className={styles.small}>
              {t("inv.due", { date: formatDate(inv.due_date) })}
            </span>
          )}
        </>
      ),
      csv: paidWord,
    },
    {
      key: "verified", header: t("inv.colVerified"),
      render: (inv) => (
        <>
          {inv.verified_at != null ? (
            <Pill tone="success">
              <span aria-hidden="true">✓</span> {t("inv.verified")}
            </Pill>
          ) : <Pill tone="warning">{t("inv.toVerify")}</Pill>}
          {inv.new_items > 0 && (
            <span className={styles.small}>
              {tn("invForm.toFinish", inv.new_items, fmtNumber)}
            </span>
          )}
        </>
      ),
      csv: (inv) => t(inv.verified_at != null ? "inv.verified" : "inv.toVerify"),
    },
    {
      key: "total", header: t("inv.colTotal"), align: "right", sortKey: "total", sortFirst: "desc",
      render: (inv) => <strong className="ds-mono">{fmtMoney2(inv.total)}</strong>,
      csv: (inv) => csvMoney(inv.total),
    },
  ];
  if (canDelete) {
    columns.push({
      key: "actions", header: "", label: "", align: "right",
      render: (inv) => (
        <RowActions
          title={inv.invoice_number}
          actions={[{
            label: t("common.delete"), tone: "danger",
            onClick: () => setPendingRemove(inv),
          }]}
        />
      ),
    });
  }

  const add = canAdd && (
    <ButtonLink to="/purchase-invoices/new" tone="primary">{t("inv.add")}</ButtonLink>
  );
  const none = data != null && data.counts.all === 0 && !filters.params.q;
  const search = (
    <Field label={t("posTx.search")}>
      <Input
        type="search"
        placeholder={t("inv.searchPlaceholder")}
        value={filters.draft.q ?? filters.params.q}
        onChange={(e) => filters.debounced("q", e.target.value)}
      />
    </Field>
  );
  // Both are the kit's table in the same place, so the search box
  // keeps its cursor when a search swaps one for the other.
  const table = perVendor ? owedTable({ owed, toolbar: search, onPay: setPaying, onOpen: open }) : (
    <DataTable
      toolbar={search}
      columns={columns}
      rows={data?.rows}
      rowKey={(inv) => inv.id}
      onRowClick={open}
      rowLabel={(inv) => t("inv.openRow", {
        number: `${inv.vendor_name} ${inv.invoice_number}`,
      })}
      isLoading={invoices.isLoading}
      isError={invoices.isError}
      error={invoices.error}
      errorMessage={t("inv.loadFailed")}
      onRetry={() => { void invoices.refetch(); }}
      emptyTitle={t(filters.params.q ? "inv.noMatch" : "inv.nothingHere")}
      emptyBody={t(filters.params.q ? "inv.noMatchBody"
        : tab === "to_verify" ? "inv.allVerified" : "inv.nonePaidSo")}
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
          { header: t("invForm.number"), csv: (inv) => inv.invoice_number },
          { header: t("inv.dueCsv"), csv: (inv) => csvDate(inv.due_date) },
          { header: t("invForm.paidOn"), csv: (inv) => csvDate(inv.paid_on) },
          { header: t("inv.checkNumber"), csv: (inv) => inv.check_number },
          { header: t("inv.verifiedByCsv"), csv: (inv) => inv.verified_by },
        ],
      }}
    />
  );

  return (
    <PageShell maxWidth="72rem">
      <PageCrumbs />
      <PageHeader title={navWord("Purchases")} tip={t("inv.tip")} actions={!none && add} />
      {none ? (
        <Card>
          <EmptyState
            title={t("inv.none")}
            body={t(canAdd ? "inv.emptyAdd" : "inv.emptyView")}
            cta={add}
          />
        </Card>
      ) : (
        <>
          <TabsBar>
            {TABS.map(([key, count, label]) => (
              <TabsButton
                key={key} active={tab === key} onClick={() => filters.setParam("tab", key)}
                count={data?.counts[count]}
                todo={key === "to_verify" || key === "not_paid"}
              >
                {t(label)}
              </TabsButton>
            ))}
          </TabsBar>
          <Card>
            <Lead tab={tab} toVerify={data?.counts.to_verify} owed={owed.data} />
            {table}
          </Card>
        </>
      )}
      {paying && (
        <PayVendor
          vendor={paying} onClose={() => setPaying(null)}
          onPaid={(ids) => {
            setPaying(null);
            purchasesChanged(qc);
            toast({
              message: tn("inv.vendorPaid", ids.length, fmtNumber, {
                vendor: paying.vendor_name,
              }),
              tone: "success", duration: 9000,
              action: { label: t("bell.undo"), onClick: () => { void takeBack(ids); } },
            });
          }}
        />
      )}
      <ConfirmDelete
        item={pendingRemove}
        title={() => t("inv.deleteTitle")}
        message={(inv) => t(
          inv.verified_at != null ? "inv.deleteVerified" : "inv.deleteMessage",
          { number: inv.invoice_number },
        )}
        run={(inv) => deleteInvoice(inv.id)}
        done={(inv) => t("inv.deleted", { number: inv.invoice_number })}
        failed={t("inv.deleteFailed")}
        onDone={() => purchasesChanged(qc)}
        onClose={() => setPendingRemove(null)}
      />
    </PageShell>
  );
}

/** What a tab with something to do asks for, in one line. */
function Lead({ tab, toVerify, owed }: {
  tab: string;
  toVerify: number | undefined;
  owed: { rows: VendorOwed[]; total: number } | undefined;
}) {
  if (tab === "to_verify" && toVerify) {
    const stock = <strong>{t("inv.notInStockYet")}</strong>;
    return (
      <p className={styles.lead}>
        {/* Opening one takes the Edit box. */}
        {hasPermission("purchases", "update") ? tNodes("inv.leadToVerify", { stock }) : stock}
      </p>
    );
  }
  if (tab === "not_paid" && owed && owed.rows.length > 0) {
    // One vendor's credit does not pay another, so it is no part of
    // what the store has to find the money for.
    const toPay = owed.rows.filter((v) => v.total > 0);
    const next = toPay.map((v) => v.next_due).filter((day) => day != null).sort()[0];
    const sum = toPay.length > 0
      ? toPay.reduce((total, v) => total + v.total, 0) : -owed.total;
    const amount = <strong className="ds-mono">{fmtMoney2(cents(sum))}</strong>;
    if (sum === 0) return null;
    return (
      <p className={styles.lead}>
        {toPay.length === 0 ? tNodes("inv.leadOwedToYou", { amount })
          : next ? tNodes("inv.leadOweDue", { amount, date: formatDate(next) })
            : tNodes("inv.leadOwe", { amount })}
      </p>
    );
  }
  return null;
}

/** The vendors with something unpaid; a row opens to its invoices. */
function owedTable({ owed, toolbar, onPay, onOpen }: {
  owed: ReturnType<typeof useVendorsOwed>;
  toolbar: ReactNode;
  onPay: (vendor: VendorOwed) => void;
  onOpen?: (inv: InvoiceRow) => void;
}) {
  const columns: DataColumn<VendorOwed>[] = [
    {
      key: "vendor", header: t("inv.colVendor"),
      render: (v) => (
        <>
          <strong className={styles.vendor}>{v.vendor_name}</strong>
          <span className={styles.small}>{tn("inv.count", v.invoices, fmtNumber)}</span>
        </>
      ),
      csv: (v) => v.vendor_name,
    },
    {
      key: "due", header: t("inv.nextDue"),
      render: (v) => (v.next_due ? formatDate(v.next_due) : t("inv.noDate")),
      csv: (v) => csvDate(v.next_due),
    },
    {
      key: "total", header: t("inv.youOwe"), align: "right",
      render: (v) => (
        <>
          <strong className="ds-mono">{fmtMoney2(v.total)}</strong>
          {v.total < 0 && <span className={styles.small}>{t("inv.theyOweYou")}</span>}
        </>
      ),
      csv: (v) => csvMoney(v.total),
    },
    {
      key: "pay", header: "", label: "", align: "right",
      render: (v) => (
        <Button
          size="sm" perm="purchases.update"
          aria-label={v.total < 0
            ? `${t("inv.gotBack")}: ${v.vendor_name}`
            : t("inv.payVendor", { vendor: v.vendor_name })}
          onClick={() => onPay(v)}
        >
          {t(v.total < 0 ? "inv.gotBack" : "inv.pay")}
        </Button>
      ),
    },
  ];
  return (
    <DataTable
      toolbar={toolbar}
      columns={columns}
      rows={owed.data?.rows}
      rowKey={(v) => v.vendor_id}
      isLoading={owed.isLoading}
      isError={owed.isError}
      error={owed.error}
      errorMessage={t("inv.loadFailed")}
      onRetry={() => { void owed.refetch(); }}
      emptyTitle={t("inv.nothingOwed")}
      emptyBody={t("inv.nothingOwedBody")}
      expandable={{
        render: (v) => <Unpaid vendor={v} onOpen={onOpen} />,
        label: (v) => t("inv.showInvoicesOf", { vendor: v.vendor_name }),
      }}
      exportCsv={{ filename: "vendors-owed", allRows: owed.data?.rows ?? [] }}
    />
  );
}

function Unpaid({ vendor, onOpen }: {
  vendor: VendorOwed;
  onOpen?: (inv: InvoiceRow) => void;
}) {
  const unpaid = useUnpaidInvoices(vendor.vendor_id);
  const columns: DataColumn<InvoiceRow>[] = [
    {
      key: "number", header: t("invForm.number"),
      render: (inv) => (
        <>
          {inv.invoice_number}
          {inv.total < 0 && <>{" "}<Pill tone="warning">{t("bought.sentBack")}</Pill></>}
        </>
      ),
    },
    { key: "date", header: t("inv.colDate"), render: (inv) => formatDate(inv.invoice_date) },
    {
      key: "due", header: t("inv.dueCsv"),
      render: (inv) => (inv.due_date ? formatDate(inv.due_date) : t("inv.noDate")),
    },
    {
      key: "total", header: t("inv.colTotal"), align: "right",
      render: (inv) => <span className="ds-mono">{fmtMoney2(inv.total)}</span>,
    },
  ];
  return (
    <DataTable
      columns={columns}
      rows={unpaid.data?.rows}
      rowKey={(inv) => inv.id}
      onRowClick={onOpen}
      rowLabel={(inv) => t("inv.openRow", {
        number: `${inv.vendor_name} ${inv.invoice_number}`,
      })}
      isLoading={unpaid.isLoading}
      isError={unpaid.isError}
      error={unpaid.error}
      errorMessage={t("inv.loadFailed")}
      onRetry={() => { void unpaid.refetch(); }}
      emptyTitle={t("inv.nothingOwed")}
    />
  );
}
