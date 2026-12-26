import { useNavigate, useSearchParams } from "react-router-dom";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  deleteItem, deleteVendor, fetchItemsPage, useCategories, useItems,
  usePriceChecks, useVendors,
  type PriceBookItem, type Vendor,
} from "../api/catalog";
import { useDepartments } from "../api/dayclose";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { csvMoney } from "../lib/csv";
import { hasPermission } from "../lib/permissions";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { ModisoftImportModal } from "./ModisoftImportModal";
import { ItemListTab } from "../components/ItemLists";
import { PriceChecksTab } from "../components/PriceChecksTab";
import { StockTab } from "../components/StockTab";
import { VendorModal } from "../components/PriceBookForms";
import {
  AppLink, Button, ButtonLink, Card, ConfirmDelete, DataTable, Field, InfoTip,
  Input, PageHeader, PageShell, RowActions, Section, Select, TabsBar,
  TabsButton, type DataColumn,
} from "../components/ui";
import styles from "./PriceBook.module.css";
import { PageCrumbs } from "../components/PageCrumbs";
import { t, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";

// Off for every store until the platform turns it on.
const DELETE_PERM = "catalog.delete";

// /app/price-book — the store's items, how many are left (Stock), the
// prices waiting for a decision, and the three lists an item picks
// from: categories, price groups, vendors. An item opens on its own
// page (routes/ItemPage.tsx). Departments are set up in one place only,
// Account → Departments (owner, 2026-11-19); an item just picks one.
// catalog.read looks an item up; changing anything needs catalog.update.

const TABS = [
  "items", "stock", "checks", "categories", "groups", "vendors",
] as const;
type Tab = (typeof TABS)[number];
const TAB_WORDS: Record<Tab, MessageKey> = {
  items: "pb.tabItems", stock: "pb.tabStock", checks: "pb.tabChecks",
  categories: "pb.tabCategories",
  groups: "pb.tabGroups", vendors: "pb.tabVendors",
};

export default function PriceBook() {
  useT(); // re-render on a language switch
  const [search, setSearch] = useSearchParams();
  // Deciding a price is the price book's Edit right.
  const canManage = hasPermission("catalog", "update");
  const tabs = TABS.filter((key) => key !== "checks" || canManage);
  const tab = tabs.find((key) => key === search.get("tab")) ?? "items";
  const checks = usePriceChecks(canManage).data;
  const waiting = checks
    ? checks.costs_up.length + checks.at_register.length : 0;
  return (
    <PageShell maxWidth="72rem">
      <PageCrumbs />
      <PageHeader
        title={
          <>
            {navWord("Price book")}
            <InfoTip text={t("pb.tip")} />
          </>
        }
      />
      <TabsBar>
        {tabs.map((key) => (
          <TabsButton
            key={key} active={tab === key}
            onClick={() => setSearch(
              key === "items" ? {} : { tab: key }, { replace: true },
            )}
          >
            {t(TAB_WORDS[key])}
            {key === "checks" && waiting > 0 && ` (${fmtNumber(waiting)})`}
          </TabsButton>
        ))}
      </TabsBar>
      {tab === "items" && <ItemsTab />}
      {tab === "stock" && <StockTab />}
      {tab === "checks" && <PriceChecksTab />}
      {tab === "categories" && <ItemListTab kind="category" />}
      {tab === "groups" && <ItemListTab kind="group" />}
      {tab === "vendors" && <VendorsTab />}
    </PageShell>
  );
}

// ── Items tab ────────────────────────────────────────────────

function ItemsTab() {
  useT(); // re-render on a language switch
  const canManage = hasPermission("catalog", "update");
  // 300ms debounce + 2-char minimum via the shared URL-filter hook
  // (CLAUDE.md "Table search UX") — same wiring as Transfers.
  const filters = useUrlFilterState({
    q: "", department_id: "", vendor_id: "", category_id: "",
  }, {
    pageSizeKey: "price-book",
    defaultSort: { key: "name", direction: "asc" },
  });
  const listQuery = {
    q: filters.params.q,
    departmentId: filters.params.department_id,
    vendorId: filters.params.vendor_id,
    categoryId: filters.params.category_id,
    sort: filters.sort?.key,
    dir: filters.sort?.direction,
  };
  const items = useItems({
    ...listQuery, page: filters.page, perPage: filters.perPage,
  });
  const departments = useDepartments();
  const vendors = useVendors();
  const categories = useCategories();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [deleting, setDeleting] = useState<PriceBookItem | null>(null);
  const [importing, setImporting] = useState(false);

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["catalog"] });
  }

  const data = items.data;
  const columns: DataColumn<PriceBookItem>[] = [
    {
      key: "code", header: t("posTx.colScanCode"), sortKey: "code",
      render: (i) => <span className={styles.posCode}>{i.pos_code}</span>,
      csv: (i) => i.pos_code,
    },
    { key: "name", header: t("posTx.colItem"), sortKey: "name", render: (i) => i.name, csv: (i) => i.name },
    { key: "department", header: t("dept.colDepartment"), render: (i) => i.department_name || "—",
      csv: (i) => i.department_name },
    { key: "category", header: t("item.category"), render: (i) => i.category_name || "—",
      csv: (i) => i.category_name },
    { key: "vendor", header: t("inv.colVendor"), render: (i) => i.vendor_name || "—", csv: (i) => i.vendor_name },
    {
      key: "price", header: t("posTx.colPrice"), align: "right", sortKey: "price", sortFirst: "desc",
      render: (i) => fmtMoney2(i.price),
      csv: (i) => csvMoney(i.price),
    },
    {
      key: "cost", header: t("pb.colCost"), align: "right", sortKey: "cost", sortFirst: "desc",
      render: (i) => (i.cost > 0 ? fmtMoney2(i.cost) : "—"),
      csv: (i) => (i.cost > 0 ? csvMoney(i.cost) : ""),
    },
    { key: "tax", header: t("posTx.colTax"), render: (i) => (i.taxed ? t("dept.taxable") : "—"),
      csv: (i) => (i.taxed ? t("dept.taxable") : "") },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (i) => (
        <RowActions
          title={i.name}
          actions={[{
            label: t("common.delete"), tone: "danger", perm: DELETE_PERM,
            onClick: () => setDeleting(i),
          }]}
        />
      ),
    },
  ];
  return (
    <Section
      title={t("pb.tabItems")}
      actions={
        canManage ? (
          <div className={styles.toolbarActions}>
            <Button
              size="sm" tone="secondary"
              onClick={() => setImporting(true)}
            >
              {t("pb.importModisoft")}
            </Button>
            <ButtonLink to="/price-book/new" tone="primary" size="sm">
              {t("pb.addItem")}
            </ButtonLink>
          </div>
        ) : undefined
      }
    >
      <Card>
        <DataTable
          toolbar={(
            <>
              <Field label={t("posTx.search")}>
                <Input
                  type="search"
                  placeholder={t("pb.searchPlaceholder")}
                  value={filters.draft.q ?? filters.params.q}
                  onChange={(e) => filters.debounced("q", e.target.value)}
                />
              </Field>
              <Field label={t("dept.colDepartment")}>
                <Select
                  value={filters.params.department_id}
                  onChange={(e) =>
                    filters.setParam("department_id", e.target.value)
                  }
                >
                  <option value="">{t("pb.all")}</option>
                  {(departments.data?.departments ?? []).map((d) => (
                    <option key={d.id} value={d.id}>{d.name}</option>
                  ))}
                </Select>
              </Field>
              <Field label={t("item.category")}>
                <Select
                  value={filters.params.category_id}
                  onChange={(e) => filters.setParam("category_id", e.target.value)}
                >
                  <option value="">{t("pb.all")}</option>
                  {(categories.data?.categories ?? []).map((c) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </Select>
              </Field>
              <Field label={t("inv.colVendor")}>
                <Select
                  value={filters.params.vendor_id}
                  onChange={(e) => filters.setParam("vendor_id", e.target.value)}
                >
                  <option value="">{t("pb.all")}</option>
                  {(vendors.data?.vendors ?? []).map((v) => (
                    <option key={v.id} value={v.id}>{v.name}</option>
                  ))}
                </Select>
              </Field>
            </>
          )}
          columns={columns}
          rows={data?.rows}
          rowKey={(i) => i.id}
          onRowClick={canManage
            ? (i) => navigate(`/price-book/${i.id}`) : undefined}
          rowLabel={(i) => t("pb.editRow", { name: i.name })}
          isLoading={items.isLoading}
          isError={items.isError}
          error={items.error}
          errorMessage={t("pb.loadFailed")}
          onRetry={() => { void items.refetch(); }}
          emptyTitle={
            filters.params.q || filters.params.department_id
            || filters.params.vendor_id || filters.params.category_id
              ? t("pb.noMatch")
              : t("pb.none")
          }
          emptyBody={
            canManage
              ? t("pb.emptyManage")
              : t("pb.emptyView")
          }
          sort={filters.sort}
          page={data && {
            page: data.page, totalPages: data.total_pages, total: data.total,
            onPage: filters.setPage,
            perPage: filters.perPage, onPerPage: filters.setPerPage,
          }}
          exportCsv={{
            filename: "price-book",
            fetchPage: (page, perPage) => fetchItemsPage({ ...listQuery, page, perPage }),
          }}
        />
      </Card>
      <ConfirmDelete
        item={deleting}
        title={(i) => t("dept.deleteTitle", { name: i.name })}
        message={() => t("pb.deleteItemBody")}
        run={(i) => deleteItem(i.id)}
        done={(i) => t("dept.deleted", { name: i.name })}
        failed={t("pb.itemDeleteFailed")}
        onDone={refresh}
        onClose={() => setDeleting(null)}
      />
      <ModisoftImportModal
        open={importing}
        onClose={() => setImporting(false)}
        onDone={() => { setImporting(false); refresh(); }}
      />
    </Section>
  );
}

// ── Vendors tab ──────────────────────────────────────────────

function VendorsTab() {
  useT(); // re-render on a language switch
  const canManage = hasPermission("catalog", "update");
  const vendors = useVendors();
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<Vendor | null>(null);
  const [deleting, setDeleting] = useState<Vendor | null>(null);

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["catalog"] });
  }

  // The row opens the vendor's popup (UI-STANDARDS §7 "Opening a
  // row"); the row menu holds only the other job, Delete.
  const columns: DataColumn<Vendor>[] = [
    { key: "name", header: t("inv.colVendor"), render: (v) => v.name },
    { key: "contact", header: t("pb.colContact"), render: (v) => v.contact_name || "—" },
    { key: "phone", header: t("common.phone"), render: (v) => v.phone || "—" },
    {
      key: "account", header: t("pb.colAccount"),
      render: (v) => (v.account_number
        ? <span className={styles.posCode}>{v.account_number}</span>
        : "—"),
    },
    { key: "items", header: t("pb.tabItems"), align: "right",
      render: (v) => (v.item_count > 0 ? (
        <AppLink
          to={`/price-book?vendor_id=${v.id}`}
          aria-label={t("pb.vendorItems", { name: v.name })}
        >
          {fmtNumber(v.item_count)}
        </AppLink>
      ) : "0") },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (v) => (
        <RowActions
          title={v.name}
          actions={[{
            label: t("common.delete"), tone: "danger", perm: DELETE_PERM,
            onClick: () => setDeleting(v),
          }]}
        />
      ),
    },
  ];

  return (
    <Section
      title={t("pb.tabVendors")}
      actions={
        canManage ? (
          <Button size="sm" onClick={() => setAdding(true)}>
            {t("pb.addVendor")}
          </Button>
        ) : undefined
      }
    >
      <Card>
        <DataTable
          columns={columns}
          rows={vendors.data?.vendors}
          rowKey={(v) => v.id}
          onRowClick={canManage ? setEditing : undefined}
          rowLabel={(v) => t("pb.editRow", { name: v.name })}
          isLoading={vendors.isLoading}
          isError={vendors.isError}
          error={vendors.error}
          errorMessage={t("pb.vendorsFailed")}
          onRetry={() => { void vendors.refetch(); }}
          emptyTitle={t("pb.noVendors")}
          emptyBody={canManage ? t("pb.noVendorsManage") : t("pb.noVendorsView")}
        />
      </Card>
      <VendorModal
        open={adding || editing != null}
        existing={editing}
        onClose={() => { setAdding(false); setEditing(null); }}
        onDone={() => { setAdding(false); setEditing(null); refresh(); }}
      />
      <ConfirmDelete
        item={deleting}
        title={(v) => t("dept.deleteTitle", { name: v.name })}
        message={() => t("pb.deleteVendorBody")}
        run={(v) => deleteVendor(v.id)}
        done={(v) => t("dept.deleted", { name: v.name })}
        failed={t("pb.vendorDeleteFailed")}
        onDone={refresh}
        onClose={() => setDeleting(null)}
      />
    </Section>
  );
}
