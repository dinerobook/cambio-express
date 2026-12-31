import { useNavigate, useSearchParams } from "react-router-dom";
import { useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  deleteItem, deleteVendor, fetchItemsPage, useCategories, useItems,
  usePriceChecks, useVendors,
  type PriceBookItem, type Vendor,
} from "../api/catalog";
import { useDepartments } from "../api/dayclose";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { csvMoney } from "../lib/csv";
import { LIST_WORDS } from "../lib/itemLists";
import { hasPermission } from "../lib/permissions";
import { useAddPopup } from "../lib/useAddPopup";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { ModisoftImportModal } from "./ModisoftImportModal";
import { AddItemModal } from "../components/AddItemModal";
import { ItemListTab } from "../components/ItemLists";
import { PriceChecksTab } from "../components/PriceChecksTab";
import { StockTab } from "../components/StockTab";
import { VendorModal } from "../components/PriceBookForms";
import {
  AppLink, Button, ButtonLink, Card, ConfirmDelete, DataTable, Field,
  Input, PageHeader, PageShell, RowActions, Select, TabsBar,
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
// page (routes/ItemPage.tsx); a new one is added in a popup here
// (components/AddItemModal.tsx). Departments are set up in one place only,
// Account → Departments (owner, 2026-11-19); an item just picks one.
// catalog.read looks an item up; changing anything needs catalog.update.
// The open tab's Add stands in the page header (UI-STANDARDS §7).

const TABS = [
  "items", "stock", "checks", "categories", "groups", "vendors",
] as const;
type Tab = (typeof TABS)[number];
const TAB_WORDS: Record<Tab, MessageKey> = {
  items: "pb.tabItems", stock: "pb.tabStock", checks: "pb.tabChecks",
  categories: LIST_WORDS.category.tab,
  groups: LIST_WORDS.group.tab, vendors: "pb.tabVendors",
};
/** What the open tab is for, behind the (i) beside the tabs. */
const TAB_TIPS: Partial<Record<Tab, MessageKey>> = {
  stock: "stock.tip", categories: LIST_WORDS.category.tip,
  groups: LIST_WORDS.group.tip,
};
/** The tabs whose Add is a popup, by the word on its button. */
const TAB_ADDS: Partial<Record<Tab, MessageKey>> = {
  items: "pb.addItem",
  categories: LIST_WORDS.category.add, groups: LIST_WORDS.group.add,
  vendors: "pb.addVendor",
};

/** What a tab with an Add popup gets from the page: the button, for
 *  its empty state, and whether the popup is open. */
interface PopupProps {
  add: ReactNode;
  adding: boolean;
  onAdded: () => void;
}

export default function PriceBook() {
  useT(); // re-render on a language switch
  const [search, setSearch] = useSearchParams();
  // Deciding a price is the price book's Edit right.
  const canManage = hasPermission("catalog", "update");
  const qc = useQueryClient();
  const tabs = TABS.filter((key) => key !== "checks" || canManage);
  const tab = tabs.find((key) => key === search.get("tab")) ?? "items";
  const checks = usePriceChecks(canManage).data;
  const waiting = checks
    ? checks.costs_up.length + checks.at_register.length : undefined;
  const adding = useAddPopup("catalog.update");
  const [importing, setImporting] = useState(false);

  /** The open tab's own button; an empty list shows it once more. */
  const addWord = TAB_ADDS[tab];
  const add = !canManage ? undefined
    : tab === "stock" ? (
      <ButtonLink to="/price-book/count" tone="primary">{t("count.title")}</ButtonLink>
    ) : addWord ? (
      <Button onClick={adding.show}>{t(addWord)}</Button>
    ) : undefined;
  const importButton = canManage && tab === "items" && (
    <Button tone="secondary" onClick={() => setImporting(true)}>
      {t("pb.importModisoft")}
    </Button>
  );
  const popup: PopupProps = { add, adding: adding.open, onAdded: adding.close };
  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={navWord("Price book")} tip={t("pb.tip")}
        actions={add && <>{importButton}{add}</>}
      />
      <TabsBar tip={TAB_TIPS[tab] ? t(TAB_TIPS[tab]) : ""}>
        {tabs.map((key) => (
          <TabsButton
            key={key} active={tab === key}
            count={key === "checks" ? waiting : undefined} todo
            onClick={() => setSearch(
              key === "items" ? {} : { tab: key }, { replace: true },
            )}
          >
            {t(TAB_WORDS[key])}
          </TabsButton>
        ))}
      </TabsBar>
      {tab === "items" && <ItemsTab add={add && <>{add}{importButton}</>} />}
      {tab === "stock" && <StockTab add={add} />}
      {tab === "checks" && <PriceChecksTab />}
      {tab === "categories" && <ItemListTab kind="category" {...popup} />}
      {tab === "groups" && <ItemListTab kind="group" {...popup} />}
      {tab === "vendors" && <VendorsTab {...popup} />}
      {tab === "items" && adding.open && <AddItemModal onClose={adding.close} />}
      <ModisoftImportModal
        open={importing}
        onClose={() => setImporting(false)}
        onDone={() => {
          setImporting(false);
          void qc.invalidateQueries({ queryKey: ["catalog"] });
        }}
      />
    </PageShell>
  );
}

// ── Items tab ────────────────────────────────────────────────

function ItemsTab({ add }: { add: ReactNode }) {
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

  const data = items.data;
  const narrowed = Boolean(filters.params.q || filters.params.department_id
    || filters.params.vendor_id || filters.params.category_id);
  const columns: DataColumn<PriceBookItem>[] = [
    {
      key: "code", header: t("item.upc"), sortKey: "code",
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
      key: "price", header: t("item.retailPrice"), align: "right", sortKey: "price", sortFirst: "desc",
      render: (i) => fmtMoney2(i.price),
      csv: (i) => csvMoney(i.price),
    },
    {
      key: "cost", header: t("item.costOfOne"), align: "right", sortKey: "cost", sortFirst: "desc",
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
  // Nothing to search in: only what to do first.
  const nothingYet = !narrowed && data?.total === 0 && !items.isPlaceholderData;
  return (
    <>
      <Card>
        <DataTable
          toolbar={!nothingYet && (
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
          emptyTitle={t(narrowed ? "pb.noMatch" : "pb.none")}
          emptyBody={narrowed ? t("pb.noMatchBody")
            : t(canManage ? "pb.emptyManage" : "pb.emptyView")}
          emptyCta={!narrowed && add}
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
        onDone={() => { void qc.invalidateQueries({ queryKey: ["catalog"] }); }}
        onClose={() => setDeleting(null)}
      />
    </>
  );
}

// ── Vendors tab ──────────────────────────────────────────────

function VendorsTab({ add, adding, onAdded }: PopupProps) {
  useT(); // re-render on a language switch
  const canManage = hasPermission("catalog", "update");
  const vendors = useVendors();
  const qc = useQueryClient();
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
    <>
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
          emptyBody={t(canManage ? "pb.noVendorsManage" : "pb.noVendorsView")}
          emptyCta={add}
        />
      </Card>
      <VendorModal
        open={adding || editing != null}
        existing={editing}
        onClose={() => { onAdded(); setEditing(null); }}
        onDone={() => { onAdded(); setEditing(null); refresh(); }}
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
    </>
  );
}
