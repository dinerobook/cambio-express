import { useSearchParams } from "react-router-dom";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import {
  updateItem, updateVendor, fetchItemsPage, useItems, useVendors,
  type PriceBookItem, type Vendor,
} from "../api/catalog";
import {
  commitPriceBookSeed, previewPriceBookSeed,
  type PriceBookHarvest,
} from "../api/posimport";
import { useDepartments } from "../api/dayclose";
import { apiErrorMessage } from "../lib/api";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { fmtMoney2 } from "../lib/formatters";
import { csvMoney } from "../lib/csv";
import { hasPermission } from "../lib/permissions";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { ModisoftImportModal } from "./ModisoftImportModal";
import { ItemModal, VendorModal } from "../components/PriceBookForms";
import {
  Alert, Button, ButtonLink, Card, Checkbox, EmptyState, ErrorState,
  DataTable, Field, InfoTip, Input, Loading, Modal, PageHeader, PageShell,
  Pill, RowActions, Section, Select, TabsBar, TabsButton, Table,
  tdStyle, thStyle, useToast, type DataColumn,
  ModalActions,
} from "../components/ui";
import styles from "./PriceBook.module.css";
import { PageCrumbs } from "../components/PageCrumbs";
import { t, tn, tNodes, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";

const SEED_COLUMNS: MessageKey[] = ["posTx.colScanCode", "posTx.colItem", "dept.colDepartment", "posTx.colPrice"];
// The code type's name: the same in every language.
const PLU_PILL = "PLU";
// The price book as a NAXML file for the register: a download from
// the API (a full request), never an in-app page.
const REGISTER_EXPORT_URL = "/api/v2/posimport/naxml/pricebook-export";

// /app/price-book — the item catalog + vendor directory (P2-2).
// Two tabs on one page: Items (paginated live search over the
// price book) and Vendors (the supplier directory items link to).
// Departments are set up in one place only, Setup → Departments
// (owner, 2026-11-19); an item just picks one. Everything here is an operator-owned catalog
// (HANDOFF.md §2 product principle) — cashiers can look items up
// (catalog.read), managing rows needs catalog.update.

export default function PriceBook() {
  useT(); // re-render on a language switch
  const [search, setSearch] = useSearchParams();
  const tab = search.get("tab") === "vendors" ? "vendors" : "items";
  function setTab(next: "items" | "vendors") {
    setSearch(next === "vendors" ? { tab: "vendors" } : {}, { replace: true });
  }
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
        <TabsButton active={tab === "items"} onClick={() => setTab("items")}>
          {t("pb.tabItems")}
        </TabsButton>
        <TabsButton
          active={tab === "vendors"}
          onClick={() => setTab("vendors")}
        >
          {t("pb.tabVendors")}
        </TabsButton>
      </TabsBar>
      {tab === "items" && <ItemsTab />}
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
    q: "", department_id: "", vendor_id: "", inactive: "",
  }, {
    pageSizeKey: "price-book",
    defaultSort: { key: "name", direction: "asc" },
  });
  const listQuery = {
    q: filters.params.q,
    departmentId: filters.params.department_id,
    vendorId: filters.params.vendor_id,
    includeInactive: filters.params.inactive === "1",
    sort: filters.sort?.key,
    dir: filters.sort?.direction,
  };
  const items = useItems({
    ...listQuery, page: filters.page, perPage: filters.perPage,
  });
  const departments = useDepartments();
  // Switched-off vendors too: their items are still here to filter.
  const vendors = useVendors(true);
  const qc = useQueryClient();
  const toastApiError = useApiErrorToast();
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<PriceBookItem | null>(null);
  const [seeding, setSeeding] = useState(false);
  const [importing, setImporting] = useState(false);

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["catalog"] });
  }

  async function toggleActive(item: PriceBookItem) {
    try {
      await updateItem(item.id, { is_active: !item.is_active });
      refresh();
    } catch (err) {
      toastApiError(err, t("pb.itemFailed"));
    }
  }

  const data = items.data;
  const columns: DataColumn<PriceBookItem>[] = [
    {
      key: "code", header: t("posTx.colScanCode"), sortKey: "code",
      render: (i) => (
        <>
          <span className={styles.posCode}>{i.pos_code}</span>
          {i.pos_code_format === "plu" && (
            <>
              {" "}
              <Pill tone="neutral">{PLU_PILL}</Pill>
            </>
          )}
        </>
      ),
      csv: (i) => i.pos_code,
    },
    { key: "name", header: t("posTx.colItem"), sortKey: "name", render: (i) => i.name, csv: (i) => i.name },
    { key: "department", header: t("dept.colDepartment"), render: (i) => i.department_name || "—",
      csv: (i) => i.department_name },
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
    { key: "tax", header: t("posTx.colTax"), render: (i) => (i.is_taxable ? t("pb.taxable") : "—"),
      csv: (i) => (i.is_taxable ? t("pb.taxable") : "") },
    {
      key: "status", header: t("common.status"),
      render: (i) => (
        <Pill tone={i.is_active ? "accent" : "neutral"}>
          {i.is_active ? t("pb.activeCsv") : t("pb.inactiveCsv")}
        </Pill>
      ),
      csv: (i) => (i.is_active ? t("pb.activeCsv") : t("pb.inactiveCsv")),
    },
    ...(canManage ? [{
      key: "actions", header: "", label: "", align: "right" as const,
      render: (i: PriceBookItem) => (
        <RowActions
          title={i.name}
          actions={[
            {
              label: i.is_active ? t("dept.deactivate") : t("dept.reactivate"),
              tone: i.is_active ? "warning" : "primary",
              onClick: () => toggleActive(i),
            },
          ]}
        />
      ),
    }] : []),
  ];
  return (
    <Section
      title={t("pb.tabItems")}
      actions={
        canManage ? (
          <div className={styles.toolbarActions}>
            <Button
              size="sm" tone="secondary"
              onClick={() => setSeeding(true)}
            >
              {t("pb.seed")}
            </Button>
            <Button
              size="sm" tone="secondary"
              onClick={() => setImporting(true)}
            >
              {t("pb.importModisoft")}
            </Button>
            <ButtonLink
              href={REGISTER_EXPORT_URL}
              download size="sm" title={t("pb.exportTitle")}
            >
              {t("pb.export")}
            </ButtonLink>
            <Button size="sm" onClick={() => setAdding(true)}>
              {t("pb.addItem")}
            </Button>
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
              {canManage && (
                <Checkbox
                  checked={filters.params.inactive === "1"}
                  onChange={(on) => filters.setParam("inactive", on ? "1" : "")}
                >
                  {t("dept.showInactive")}
                </Checkbox>
              )}
            </>
          )}
          columns={columns}
          rows={data?.rows}
          rowKey={(i) => i.id}
          onRowClick={canManage ? setEditing : undefined}
          rowLabel={(i) => t("pb.editRow", { name: i.name })}
          isLoading={items.isLoading}
          isError={items.isError}
          error={items.error}
          errorMessage={t("pb.loadFailed")}
          onRetry={() => { void items.refetch(); }}
          emptyTitle={
            filters.params.q || filters.params.department_id
            || filters.params.vendor_id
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
      <ItemModal
        open={adding || editing != null}
        existing={editing}
        departments={departments.data?.departments ?? []}
        vendors={vendors.data?.vendors ?? []}
        onClose={() => { setAdding(false); setEditing(null); }}
        onDone={() => { setAdding(false); setEditing(null); refresh(); }}
        onOpenExisting={(item) => { setAdding(false); setEditing(item); }}
      />
      <SeedModal
        open={seeding}
        onClose={() => setSeeding(false)}
        onDone={() => { setSeeding(false); refresh(); }}
      />
      <ModisoftImportModal
        open={importing}
        onClose={() => setImporting(false)}
        onDone={() => { setImporting(false); refresh(); }}
      />
    </Section>
  );
}

// ── Seed-from-register modal (P2-3 warm start) ───────────────

function SeedModal({
  open, onClose, onDone,
}: {
  open: boolean;
  onClose: () => void;
  onDone: () => void;
}) {
  useT(); // re-render on a language switch
  return (
    <Modal
      open={open}
      onClose={onClose}
      // lg: the five-column list of scan codes, names and the
      // "already added" pill didn't fit a md popup and scrolled sideways.
      size="lg"
      title={
        <>
          {t("pb.seedTitle")}
          <InfoTip text={t("pb.seedTip")} />
        </>
      }
    >
      {open && <SeedPreview onClose={onClose} onDone={onDone} />}
    </Modal>
  );
}

function SeedPreview({
  onClose, onDone,
}: {
  onClose: () => void;
  onDone: () => void;
}) {
  // Fresh fetch per open: the preview re-parses staged journals
  // server-side, so never serve it from cache.
  const previewQuery = useQuery<PriceBookHarvest>({
    queryKey: ["posimport", "pricebook-preview"],
    queryFn: previewPriceBookSeed,
    gcTime: 0,
    staleTime: 0,
  });
  useT(); // re-render on a language switch
  const preview = previewQuery.data ?? null;
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  async function onCommit() {
    setBusy(true);
    setError(null);
    try {
      const result = await commitPriceBookSeed();
      toast({
        message: result.skipped_existing
          ? tn("pb.seededSkipped", result.created, String, { skipped: result.skipped_existing })
          : tn("pb.seeded", result.created),
        tone: "success",
      });
      onDone();
    } catch (err) {
      setError(
        apiErrorMessage(err, t("pb.seedFailed")),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={styles.modalForm}>
      {error && <Alert tone="error">{error}</Alert>}
      {previewQuery.isLoading && <Loading />}
      {previewQuery.isError && (
        <ErrorState
          message={t("pb.readFailed")}
          onRetry={() => { void previewQuery.refetch(); }}
        />
      )}
      {preview != null && preview.items.length === 0 && (
        <EmptyState
          title={t("pb.noData")}
          body={t("pb.noDataBody")}
        />
      )}
      {preview != null && preview.items.length > 0 && (
        <>
          <p>
            {tNodes("pb.found", {
              found: <strong>{preview.items.length}</strong>,
              new: <strong>{preview.new_count}</strong>,
              existing: preview.existing_count,
            })}
            <InfoTip text={t("pb.foundTip")} />
          </p>
          <div style={{ maxHeight: "18rem", overflowY: "auto" }}>
            <Table>
              <thead>
                <tr>
                  {SEED_COLUMNS.map(
                    (h) => <th key={h} style={thStyle}>{t(h)}</th>,
                  )}
                  <th style={thStyle} />
                </tr>
              </thead>
              <tbody>
                {preview.items.slice(0, 50).map((i) => (
                  <tr key={i.pos_code}>
                    <td style={tdStyle}>
                      <span className={styles.posCode}>{i.pos_code}</span>
                    </td>
                    <td style={tdStyle}>{i.description || "—"}</td>
                    <td style={tdStyle}>{i.department_name || "—"}</td>
                    <td style={tdStyle}>{fmtMoney2(i.price)}</td>
                    <td style={tdStyle}>
                      {i.already_in_price_book && (
                        <Pill tone="neutral">{t("pb.alreadyAdded")}</Pill>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
          {preview.items.length > 50 && (
            <p>{t("pb.more", { count: preview.items.length - 50 })}</p>
          )}
        </>
      )}
      <ModalActions>
        <Button tone="secondary" type="button" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button
          type="button" busy={busy}
          disabled={busy || preview == null || preview.new_count === 0}
          onClick={() => { void onCommit(); }}
        >
          {preview != null && preview.new_count > 0
            ? tn("pb.addN", preview.new_count)
            : t("pb.nothing")}
        </Button>
      </ModalActions>
    </div>
  );
}

// ── Vendors tab ──────────────────────────────────────────────

function VendorsTab() {
  useT(); // re-render on a language switch
  const canManage = hasPermission("catalog", "update");
  const [showInactive, setShowInactive] = useState(false);
  const vendors = useVendors(showInactive);
  const qc = useQueryClient();
  const toastApiError = useApiErrorToast();
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<Vendor | null>(null);

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["catalog"] });
  }

  async function toggleActive(v: Vendor) {
    try {
      await updateVendor(v.id, { is_active: !v.is_active });
      refresh();
    } catch (err) {
      toastApiError(err, t("pb.vendorFailed"));
    }
  }

  // The row opens the vendor's popup (UI-STANDARDS §7 "Opening a
  // row"); the row menu holds only the other job, Deactivate.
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
    { key: "items", header: t("pb.tabItems"), align: "right", render: (v) => v.item_count },
    {
      key: "status", header: t("common.status"),
      render: (v) => (
        <Pill tone={v.is_active ? "accent" : "neutral"}>
          {v.is_active ? t("pb.activeCsv") : t("pb.inactiveCsv")}
        </Pill>
      ),
    },
    ...(canManage ? [{
      key: "actions", header: "", label: "", align: "right" as const,
      render: (v: Vendor) => (
        <RowActions
          title={v.name}
          actions={[
            {
              label: v.is_active ? t("dept.deactivate") : t("dept.reactivate"),
              tone: v.is_active ? "warning" : "primary",
              onClick: () => toggleActive(v),
            },
          ]}
        />
      ),
    }] : []),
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
          toolbar={canManage ? (
            <Checkbox checked={showInactive} onChange={setShowInactive}>
              {t("dept.showInactive")}
            </Checkbox>
          ) : undefined}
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
    </Section>
  );
}
