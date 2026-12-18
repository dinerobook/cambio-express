import { useMemo } from "react";

import {
  fetchSuperadminAuditLog,
  useSuperadminAuditLog,
  type SuperadminAuditRow,
} from "../api/superadmin";
import { canDo } from "../lib/access";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Card, Empty, Input, PageHeader, PageShell,
} from "../components/ui";
import { AuditTable, type AuditTableRow } from "../components/AuditTable";
import { auditActionsMatching } from "../components/auditFilters";
import { PageCrumbs } from "../components/PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import { getLanguage, tn, useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// Platform-wide superadmin audit log at /app/superadmin/audit-log.
// Every superadmin and team mutation with actor + target + details.
//
// Actions and targets read in plain words in the reader's language
// (`auditActionLabel` / `auditTargetLabel`), the target by name with a
// link to its page where there is one. The search box applies as you
// type (300ms debounce, 2-char minimum) and lives in the URL, like
// every list page: the server matches who did it, the details, the
// target and the action ("disable user" finds disable_user), and the
// action slugs whose words here hold the search ride along, so a
// Spanish search finds rows too.

export default function SuperadminAuditLog() {
  const t = useT();
  const filters = useUrlFilterState(
    { q: "" }, { pageSizeKey: "superadmin-audit-log" },
  );
  const raw = filters.params.q.trim();
  const q = raw.length >= 2 ? raw : "";
  const lang = getLanguage();
  // Recomputed when the words or the language change.
  const actions = useMemo(() => (lang && q ? auditActionsMatching(q) : []), [q, lang]);

  const { data, isLoading, isError, error, refetch } = useSuperadminAuditLog(
    filters.page, q, filters.perPage, actions,
  );

  if (!canDo("sa_audit_log.read")) {
    return (
      <PageShell>
        <PageHeader title={navWord("Audit log")} />
        <Empty>{t("sa.scopeRequired")}</Empty>
      </PageShell>
    );
  }

  return (
    <PageShell>

      <PageCrumbs />

      <PageHeader
        title={navWord("Audit log")}
        subtitle={data
          ? (q
            ? tn("saAudit.entriesMatching", data.total, fmtNumber, { action: q })
            : tn("saAudit.entries", data.total, fmtNumber))
          : "—"}
      />

      <Card>
        <AuditTable
          toolbar={(
            <Input
              type="search"
              value={filters.draft.q ?? filters.params.q}
              placeholder={t("saAudit.filter")}
              aria-label={t("saAudit.filter")}
              onChange={(e) => filters.debounced("q", e.target.value)}
            />
          )}
          rows={data?.rows.map(toAuditTableRow)}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          emptyTitle={t("saAudit.empty")}
          page={data && {
            page: data.page, totalPages: data.total_pages, total: data.total,
            onPage: filters.setPage,
            perPage: filters.perPage, onPerPage: filters.setPerPage,
          }}
          exportCsv={{
            filename: "platform-audit-log",
            // Platform data leaving the app: the platform export right.
            perm: "sa_reports_export.update",
            fetchPage: (p, n) => fetchSuperadminAuditLog(p, q, n, actions).then((r) => ({
              ...r, rows: r.rows.map(toAuditTableRow),
            })),
          }}
        />
      </Card>
    </PageShell>
  );
}

/** Where a platform audit row's target opens, or nothing when it has
 *  no page (a store switch, the whole platform, several stores). A
 *  link the viewer may not open shows as text (`AppLink`). */
function auditTargetHref(r: SuperadminAuditRow): string | undefined {
  const id = r.target_id;
  if (!/^\d+$/.test(id)) return undefined;
  switch (r.target_type) {
    case "store":
      return `/superadmin/stores/${id}/drill`;
    case "user":
      // The Users page finds a login by its name; one without a name
      // any more opens its store's people.
      if (r.target_name) return `/superadmin/users?q=${encodeURIComponent(r.target_name)}`;
      return r.target_store_id != null
        ? `/superadmin/stores/${r.target_store_id}/drill?tab=users` : undefined;
    case "staff":
      return "/superadmin/staff";
    case "staff_role":
      return `/superadmin/staff/roles/${id}`;
    case "support_ticket":
      return `/superadmin/tickets?q=${encodeURIComponent(`#${id}`)}`;
    case "announcement":
      return "/superadmin/announcements";
    case "discount":
      return "/superadmin/discounts";
    case "department_type":
    case "department_type_group":
      return "/superadmin/department-types";
    default:
      return undefined;
  }
}

/** The platform log's rows in the shared audit table's shape: the
 *  acting superadmin or team member is the actor; the target reads
 *  by name when it still exists, else by its number. */
function toAuditTableRow(r: SuperadminAuditRow): AuditTableRow {
  const label = r.target_name || (r.target_type && r.target_id ? `#${r.target_id}` : "");
  return {
    ts: r.created_at,
    user_name: r.admin_name,
    action: r.action,
    target_type: r.target_type,
    target_id: r.target_id,
    target_label: label,
    target_href: label ? auditTargetHref(r) : undefined,
    summary: r.details,
    source: "superadmin",
  };
}
