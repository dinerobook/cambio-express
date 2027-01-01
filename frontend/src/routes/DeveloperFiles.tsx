import { useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";

import { useSessionStatus } from "../api/account";
import {
  devFileTypeLabel, useDevDeletePreview, useDevFiles, type DevFileRow,
} from "../api/developer";
import { DeleteFilesDialog } from "../components/DeleteFilesDialog";
import { DeveloperTabs } from "../components/DeveloperTabs";
import { DevImportPill } from "../components/DevImportPill";
import { DevRepeatPill } from "../components/DevRepeatPill";
import {
  AppLink, Button, Card, DataTable, InfoTip, KpiCard, KpiGrid, PageHeader,
  PageShell, Section, tokens, type DataColumn,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { homePathFor } from "../lib/home";
import { getCurrentIdentity } from "../lib/auth";
import { formatDate, formatTimestamp } from "../lib/datetime";
import { fmtNumber } from "../lib/formatters";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { t, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";
import styles from "./DeveloperFiles.module.css";

// /app/developer/files — the store's Developer tab (owner,
// 2026-11-20). Only a superadmin signed in AS the store reaches it:
// the sidebar shows it only then (navConfig `impersonation`), anyone
// else is sent home, and the server refuses its routes to them.
//
// The BOOutBox tab (BOInBox is DeveloperBoInBox.tsx). Every Passport
// file the register sent, newest first. It opens on all of them: opened
// on "Not imported", a store whose files all arrived looked empty
// (owner, 2026-12-28). The filters live in the URL,
// so a link opens the exact list. It only reads, but for "Delete
// files": a superadmin deletes the files of a range of booked days
// (DeleteFilesDialog; the server refuses a day not booked yet).

const STATUSES: { value: string; label: MessageKey }[] = [
  { value: "not_imported", label: "dev.notImported" },
  { value: "imported", label: "dev.imported" },
  // P11: a transaction that arrived again in another file, changed.
  { value: "different", label: "dev.different" },
];

const KINDS: { value: string; label: MessageKey }[] = [
  { value: "journal", label: "dev.kindJournal" },
  { value: "movement", label: "dev.kindMovement" },
  { value: "pdf", label: "dev.kindPdf" },
  { value: "unknown", label: "dev.kindUnknown" },
];

const MONO = { fontFamily: tokens.fontMono };

// Built during render so the headings follow a language switch.
const columns = (): DataColumn<DevFileRow>[] => [
  {
    key: "file", header: t("dev.colFile"), sortKey: "filename",
    render: (r) => (
      <AppLink to={`/developer/files/${r.id}`} className="ds-link" style={MONO}>
        {r.filename}
      </AppLink>
    ),
  },
  { key: "type", header: t("dev.colType"), render: (r) => devFileTypeLabel(r) },
  {
    key: "day", header: t("dev.colDay"), sortKey: "business_date", sortFirst: "desc",
    kind: "date", render: (r) => (r.business_date ? formatDate(r.business_date) : "—"),
  },
  {
    key: "received", header: t("dev.colReceived"), sortKey: "received", sortFirst: "desc",
    kind: "date", render: (r) => formatTimestamp(r.received_at),
  },
  {
    key: "status", header: t("dev.colStatus"),
    render: (r) => (
      <div className={styles.statusCell}>
        <DevImportPill row={r} />
        <DevRepeatPill row={r} />
      </div>
    ),
  },
  {
    key: "reason", header: t("dev.colReason"),
    render: (r) => (r.repeat_of_file ? (
      // A repeat (P11) links to the file whose copy counts.
      r.repeat_of_id !== null ? (
        <AppLink to={`/developer/files/${r.repeat_of_id}`} className="ds-link">
          {t("dev.repeatOf", { file: r.repeat_of_file })}
        </AppLink>
      ) : t("dev.repeatOf", { file: r.repeat_of_file })
    ) : <span className={styles.reason}>{r.reason || "—"}</span>),
  },
];

export default function DeveloperFiles() {
  useT(); // re-render on a language switch
  const navigate = useNavigate();
  const identity = getCurrentIdentity();
  const session = useSessionStatus();
  const impersonating = !!session.data?.impersonation;
  const filters = useUrlFilterState({
    q: "", status: "", kind: "", start: "", end: "",
  }, {
    pageSizeKey: "developer-files",
    defaultSort: { key: "received", direction: "desc" },
  });
  const sort = filters.sort!;
  const list = useDevFiles({
    q: filters.params.q, status: filters.params.status, kind: filters.params.kind,
    start: filters.params.start, end: filters.params.end,
    sort: sort.key, direction: sort.direction,
    page: filters.page, perPage: filters.perPage,
  }, impersonating);
  const data = list.data;
  // The days a delete may not touch, and whether this login may
  // delete at all (a staff login's tab only reads).
  const locks = useDevDeletePreview("", "", impersonating);
  const [deleting, setDeleting] = useState(false);

  if (session.data && !impersonating) {
    return <Navigate to={homePathFor(identity, session.data.features)} replace />;
  }

  return (
    <PageShell maxWidth="76rem">
      <PageCrumbs />
      <PageHeader
        title={
          <>
            {navWord("Developer")}
            <InfoTip text={t("dev.tip")} />
          </>
        }
        subtitle={t("dev.subtitle", {
          store: session.data?.store_name ?? "",
          id: identity?.store_id ?? "",
        })}
        actions={locks.data?.can_delete ? (
          <Button tone="danger" onClick={() => setDeleting(true)}>
            {t("dev.del.button")}
          </Button>
        ) : undefined}
      />
      <DeveloperTabs />
      {locks.data?.can_delete && (
        <DeleteFilesDialog
          open={deleting}
          onClose={() => setDeleting(false)}
          locks={locks.data}
        />
      )}

      {data && (
        <KpiGrid>
          <KpiCard label={t("dev.kpiFiles")} value={fmtNumber(data.summary.files)} />
          <KpiCard
            label={t("dev.kpiNotImported")}
            value={fmtNumber(data.summary.not_imported)}
            tone={data.summary.not_imported > 0 ? "negative" : "positive"}
          />
          <KpiCard
            label={t("dev.kpiDifferent")}
            value={fmtNumber(data.summary.different_content)}
            tone={data.summary.different_content > 0 ? "negative" : "positive"}
          />
          <KpiCard
            label={t("dev.kpiLast")}
            value={formatTimestamp(data.summary.last_received_at)}
          />
        </KpiGrid>
      )}

      <Section title={t("dev.files")}>
        <Card>
          <DataTable
            controls={filters}
            search={t("dev.searchPlaceholder")} searchLabel={t("dev.searchLabel")}
            filters={[
              {
                key: "status", label: t("dev.statusLabel"), any: t("dev.statusAll"),
                options: STATUSES.map((s) => ({ value: s.value, label: t(s.label) })),
              },
              {
                key: "kind", label: t("dev.kindLabel"), any: t("dev.kindAll"),
                options: KINDS.map((k) => ({ value: k.value, label: t(k.label) })),
              },
              { type: "dates", from: "start", to: "end", label: t("dev.days") },
            ]}
            columns={columns()}
            rows={data?.rows}
            rowKey={(r) => r.id}
            onRowClick={(r) => navigate(`/developer/files/${r.id}`)}
            rowLabel={(r) => t("dev.openFile", { file: r.filename })}
            sort={sort}
            isLoading={list.isLoading || !session.data}
            isError={list.isError} error={list.error}
            onRetry={() => { void list.refetch(); }}
            errorMessage={t("dev.loadFailed")}
            emptyTitle={data?.summary.files === 0 ? t("dev.none") : t("dev.empty")}
            emptyBody={data?.summary.files === 0 ? t("dev.noneBody") : t("dev.emptyBody")}
            page={data && {
              page: data.page, totalPages: data.total_pages, total: data.total,
              onPage: filters.setPage,
              perPage: filters.perPage, onPerPage: filters.setPerPage,
            }}
          />
        </Card>
      </Section>
    </PageShell>
  );
}
