import { useMyActivity } from "../api/account";
import { Card, InfoTip, PageHeader, PageShell } from "../components/ui";
import { AuditTable } from "../components/AuditTable";
import { auditActionsMatching, useAuditFilters } from "../components/auditFilters";
import { useHasMsb } from "../lib/useHasMsb";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { PageCrumbs } from "../components/PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import { tn, useT } from "../i18n";

// /app/account/activity — cross-store per-user audit feed.
// Mirrors /app/admin/audit-log visually but is scoped to "things
// I did" across every store I've touched (handy for a multi-
// store cashier or an admin who works behind the counter).

export default function AccountActivity() {
  const t = useT();
  const msb = useHasMsb();
  const filters = useUrlFilterState(
    { q: "", target: "", action: "" },
    { pageSizeKey: "my-activity" },
  );
  const { q, target, action } = filters.params;
  const { page, perPage } = filters;
  const audit = useAuditFilters(target);

  const { data, isLoading, isError, error, refetch } = useMyActivity({
    q, actions: auditActionsMatching(q), target, action, page, perPage,
  });

  return (
    <PageShell>

      <PageCrumbs />

      <PageHeader
        title={
          <>
            {t("audit.myTitle")}
            <InfoTip text={t(msb ? "audit.myTip" : "audit.myTipShop")} />
          </>
        }
        subtitle={data ? tn("audit.events", data.total, fmtNumber) : "—"}
      />

      <Card>
        <AuditTable
          controls={filters} search={t("saAudit.filter")}
          filters={audit}
          who="store"
          rows={data?.rows}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          emptyTitle={t("audit.logEmpty")} emptyBody={t("audit.myEmptyBody")}
          page={data && {
            page: data.page, totalPages: data.total_pages, total: data.total,
            onPage: filters.setPage,
            perPage, onPerPage: filters.setPerPage,
          }}
        />
      </Card>

    </PageShell>
  );
}
