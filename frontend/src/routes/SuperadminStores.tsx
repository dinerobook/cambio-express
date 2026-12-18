import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  bulkStoreAction,
  useSuperadminStoresPage,
  type SuperadminStoreRow,
} from "../api/superadmin";
import { billingCycleLabel, planLabel, planTone } from "../api/billing";
import { canAccess, canDo } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { formatDate, parseTimestamp, todayIso } from "../lib/datetime";
import { useStoreSelection } from "../lib/useStoreSelection";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Alert, Button, Checkbox, ConfirmDialog,
  Card, DataTable, Empty, Input, PageHeader, PageShell, Pill,
  Select, useToast, type DataColumn,
} from "../components/ui";
import styles from "./SuperadminStores.module.css";
import { StoreFormModal } from "../components/StoreFormModal";
import { PageCrumbs } from "../components/PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import { t as translate, tn, useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// Platform-wide stores list at /app/superadmin/stores — superadmin's
// "what's going on across all customers?" view. Search, plan and
// on / off filters, sort and paging run on the server and live in the
// URL (the dashboard's tiles open it filtered); the bulk bar acts on
// the stores ticked on this page.

type BulkAction = "extend_trial" | "enable" | "disable";

// The bulk bar's three buttons (audit 2026-12-17: a direct button per
// action, no dropdown + Apply). Each shows only to whoever holds the
// right its single-store button needs.
const TRIAL_DAYS = 14;

export default function SuperadminStores() {
  const t = useT();
  // Ticking stores only feeds the bulk bar: without the bulk right
  // there is no tick column and no bar.
  const canBulk = canDo("sa_store_bulk.update")
    && (canDo("sa_store_trial.update") || canDo("sa_store_active.update"));
  const filters = useUrlFilterState({ q: "", plan: "", status: "" }, {
    pageSizeKey: "superadmin-stores",
    defaultSort: { key: "created", direction: "desc" },
  });
  const { q, plan, status } = filters.params;
  const listQuery = {
    q: q.length >= 2 ? q : "",
    sort: filters.sort?.key,
    dir: filters.sort?.direction,
    plan, status,
  };
  const { data, isLoading, isError, error, refetch } = useSuperadminStoresPage({
    ...listQuery, page: filters.page, perPage: filters.perPage,
  });
  const qc = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const navigate = useNavigate();
  const [bulkBusy, setBulkBusy] = useState<BulkAction | null>(null);
  const [bulkError, setBulkError] = useState<string | null>(null);
  const [askOff, setAskOff] = useState(false);

  // Selection is over the stores on screen: "Select all" means the
  // visible rows, and a bulk action never reaches a store the search
  // or another page has hidden.
  const visibleIds = (data?.rows ?? []).map((r) => r.store_id);
  const selection = useStoreSelection(visibleIds);
  const selected = selection.selected.filter((id) => visibleIds.includes(id));

  // Built during render so the headers follow a language switch.
  const columns = storeColumns({
    selectable: canBulk,
    isSelected: selection.isSelected,
    allSelected: selection.allSelected,
    onToggle: selection.toggle,
    onToggleAll: selection.toggleAll,
  });

  async function runBulk(action: BulkAction) {
    if (selected.length === 0) return;
    setBulkBusy(action);
    setBulkError(null);
    try {
      const res = action === "extend_trial"
        ? await bulkStoreAction(selected, action, TRIAL_DAYS)
        : await bulkStoreAction(selected, action);
      // The count is the stores that changed; the ones left as they
      // were are named (a paid store gets no trial days, a store
      // already on stays on).
      toast({ message: tn("saStores.updated", res.count, fmtNumber), tone: "success" });
      const skipped = (res.results ?? []).filter((r) => r.skipped).map((r) => r.name ?? "");
      if (skipped.length > 0) {
        toast({ message: t("saStores.notChanged", { names: skipped.join(", ") }), tone: "warning" });
      }
      selection.clear();
      setAskOff(false);
      // The dashboard and Billing count these stores too.
      void qc.invalidateQueries({ queryKey: ["superadmin"] });
    } catch (err) {
      // Turning off shows a refusal inside its dialog; the others
      // under the bar. The selection stays for another try.
      setBulkError(apiErrorMessage(err, t("saStores.bulkFailed")));
    } finally {
      setBulkBusy(null);
    }
  }

  if (!canDo("sa_stores.read")) {
    return (
      <PageShell>
        <PageHeader title={navWord("Stores")} />
        <Empty>{t("sa.scopeRequired")}</Empty>
      </PageShell>
    );
  }

  const filtered = q.length >= 2 || Boolean(plan) || Boolean(status);
  return (
    <PageShell>

      <PageCrumbs />

      <PageHeader
        title={navWord("Stores")}
        subtitle={data
          ? tn(filtered ? "saStores.matches" : "saStores.stores", data.total, fmtNumber)
          : "—"}
        actions={(
          <Button tone="primary" perm="sa_stores.create" onClick={() => setAdding(true)}>
            {t("saStores.newStore")}
          </Button>
        )}
      />
      {adding && <StoreFormModal onClose={() => setAdding(false)} />}

      {canBulk && selected.length > 0 && (
        <div className={styles.bulkBar}>
          <span className={styles.bulkCount}>
            {tn("saStores.selected", selected.length, fmtNumber)}
          </span>
          <Button
            size="sm" tone="secondary" perm="sa_store_trial.update"
            busy={bulkBusy === "extend_trial"} disabled={bulkBusy != null}
            onClick={() => { void runBulk("extend_trial"); }}
          >
            {t("saStores.addTrialDays")}
          </Button>
          <Button
            size="sm" tone="secondary" perm="sa_store_active.update"
            busy={bulkBusy === "enable"} disabled={bulkBusy != null}
            onClick={() => { void runBulk("enable"); }}
          >
            {t("saStores.turnOn")}
          </Button>
          {/* Turning stores off locks their people out: it asks first. */}
          <Button
            size="sm" tone="danger" perm="sa_store_active.update"
            disabled={bulkBusy != null}
            onClick={() => { setBulkError(null); setAskOff(true); }}
          >
            {t("saStores.turnOff")}
          </Button>
          <Button tone="secondary" size="sm" onClick={selection.clear} disabled={bulkBusy != null}>
            {t("saStores.clear")}
          </Button>
        </div>
      )}

      {bulkError && !askOff && <Alert tone="error">{bulkError}</Alert>}

      <ConfirmDialog
        open={askOff}
        title={tn("saStores.turnOffTitle", selected.length, fmtNumber)}
        message={t("saStores.turnOffBody")}
        confirmLabel={t("saStores.turnOff")}
        confirmTone="danger"
        busy={bulkBusy === "disable"}
        error={askOff ? bulkError : null}
        onConfirm={() => { void runBulk("disable"); }}
        onCancel={() => { setAskOff(false); setBulkError(null); }}
      />

      <Card>
        <DataTable
          toolbar={(
            <>
              <Input
                type="search"
                value={filters.draft.q ?? q}
                placeholder={t("saStores.search")}
                aria-label={t("saStores.searchLabel")}
                onChange={(e) => filters.debounced("q", e.target.value)}
              />
              <Select
                aria-label={t("saStores.colPlan")}
                value={plan}
                onChange={(e) => filters.setParam("plan", e.target.value)}
              >
                <option value="">{t("saStores.anyPlan")}</option>
                <option value="trial">{t("saStores.planTrial")}</option>
                <option value="paid">{t("saStores.planPaid")}</option>
                <option value="inactive">{t("saStores.planCancelled")}</option>
              </Select>
              <Select
                aria-label={t("saStores.statusFilter")}
                value={status}
                onChange={(e) => filters.setParam("status", e.target.value)}
              >
                <option value="">{t("saStores.anyStatus")}</option>
                <option value="on">{t("saStores.statusOn")}</option>
                <option value="off">{t("saStores.statusOff")}</option>
              </Select>
            </>
          )}
          columns={columns}
          rows={data?.rows}
          rowKey={(r) => r.store_id}
          // A row opens its store (UI-STANDARDS §7 "Opening a row"),
          // for anyone the store's page lets in.
          onRowClick={canAccess("/superadmin/stores/0/drill")
            ? (r) => navigate(`/superadmin/stores/${r.store_id}/drill`) : undefined}
          rowLabel={(r) => t("common.openNamed", { name: r.name })}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          emptyTitle={t("saStores.empty")}
          sort={filters.sort}
          page={data && {
            page: data.page ?? 1, totalPages: data.total_pages ?? 1, total: data.total,
            onPage: filters.setPage,
            perPage: filters.perPage, onPerPage: filters.setPerPage,
          }}
        />
      </Card>
    </PageShell>
  );
}

function storeColumns({ selectable, isSelected, allSelected, onToggle, onToggleAll }: {
  selectable: boolean;
  isSelected: (id: number) => boolean;
  allSelected: boolean;
  onToggle: (id: number) => void;
  onToggleAll: () => void;
}): DataColumn<SuperadminStoreRow>[] {
  const t = translate;
  const selectColumn: DataColumn<SuperadminStoreRow>[] = selectable ? [
    {
      key: "select", label: "",
      header: (
        <Checkbox
          checked={allSelected} onChange={onToggleAll}
          aria-label={t("saStores.selectAll")}
        />
      ),
      render: (r) => (
        <Checkbox
          checked={isSelected(r.store_id)}
          onChange={() => onToggle(r.store_id)}
          aria-label={t("saStores.selectOne", { name: r.name })}
        />
      ),
    },
  ] : [];
  return [
    ...selectColumn,
    {
      key: "store", header: t("saStores.colStore"), sortKey: "name",
      render: (r) => (
        <div>
          <div className={styles.storeName}>{r.name}</div>
          <div className={styles.storeMeta}>
            {r.slug}
            {r.email ? ` · ${r.email}` : ""}
          </div>
        </div>
      ),
    },
    {
      key: "plan", header: t("saStores.colPlan"), sortKey: "plan",
      render: (r) => <PlanPill plan={r.plan} cycle={r.billing_cycle} />,
    },
    {
      key: "status", header: t("common.status"), sortKey: "status", sortFirst: "desc",
      render: (r) => (
        <Pill tone={r.is_active ? "accent" : "neutral"}>
          {r.is_active ? t("common.active") : t("common.inactive")}
        </Pill>
      ),
    },
    { key: "trial", header: t("saStores.colTrial"), render: (r) => <TrialCell row={r} /> },
    {
      key: "stripe", header: STRIPE,
      render: (r) => (r.stripe_customer_id ? (
        <span className={styles.stripeId}>
          {r.stripe_customer_id.slice(0, 14)}…
        </span>
      ) : (
        <span className="ds-muted">—</span>
      )),
    },
    {
      key: "created", header: t("saStores.colCreated"), sortKey: "created", sortFirst: "desc",
      render: (r) => <span className={styles.monoMuted}>{formatDate(r.created_at)}</span>,
    },
  ];
}

// A product name: the same in every language.
const STRIPE = "Stripe";

function PlanPill({ plan, cycle }: { plan: string; cycle: string }) {
  return (
    <Pill tone={planTone(plan)}>
      {planLabel(plan)}{cycle ? ` · ${billingCycleLabel(cycle)}` : ""}
    </Pill>
  );
}

function TrialCell({ row }: { row: SuperadminStoreRow }) {
  const t = useT();
  if (row.data_retention_until) {
    return (
      <span className={styles.trialRetention}>
        {t("saStores.purge", { date: formatDate(row.data_retention_until) })}
      </span>
    );
  }
  if (row.plan === "trial" && row.trial_ends_at) {
    // A date already gone says so: "Trial ended", not "Trial ends".
    // Compared as store days: the trial's last day against today.
    const end = parseTimestamp(row.trial_ends_at);
    const ended = end != null && todayIso(end) < todayIso();
    return (
      <span className={ended ? styles.trialEnded : styles.trialEnds}>
        {t(ended ? "saStores.trialEnded" : "saStores.trialEnds", {
          date: formatDate(row.trial_ends_at),
        })}
      </span>
    );
  }
  return <span className="ds-muted">—</span>;
}
