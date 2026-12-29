import { Navigate, useNavigate } from "react-router-dom";

import { useSessionStatus } from "../api/account";
import {
  BOINBOX_KINDS, boInBoxKindLabel, devFileSize, useDevBoInBoxFiles,
  type DevBoInBoxRow,
} from "../api/developer";
import { DeveloperTabs } from "../components/DeveloperTabs";
import { PageCrumbs } from "../components/PageCrumbs";
import {
  AppLink, Card, DataTable, DateInput, InfoTip, Input, KpiCard, KpiGrid,
  PageHeader, PageShell, Section, Select, tokens, type DataColumn,
} from "../components/ui";
import { homePathFor } from "../lib/home";
import { getCurrentIdentity } from "../lib/auth";
import { formatTimestamp } from "../lib/datetime";
import { fmtNumber } from "../lib/formatters";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { t, useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// /app/developer/files/boinbox — the BOInBox tab: every file a back
// office wrote for this store's Passport (item changes, fuel prices,
// report requests), newest first. Same gate as the BOOutBox tab
// (DeveloperFiles.tsx). It only reads: these files make no books, so
// there is no "imported" and no business day.

const MONO = { fontFamily: tokens.fontMono };
const HOME = "/developer/files/boinbox";

// Built during render so the headings follow a language switch.
const columns = (): DataColumn<DevBoInBoxRow>[] => [
  {
    key: "file", header: t("dev.colFile"), sortKey: "filename",
    render: (r) => (
      <AppLink to={`${HOME}/${r.id}`} className="ds-link" style={MONO}>
        {r.filename}
      </AppLink>
    ),
  },
  { key: "type", header: t("dev.colType"), render: (r) => boInBoxKindLabel(r.kind) },
  {
    key: "document", header: t("dev.in.colDocument"),
    render: (r) => (r.document ? <span style={MONO}>{r.document}</span> : "—"),
  },
  {
    key: "size", header: t("dev.fileSize"), sortKey: "size", sortFirst: "desc",
    align: "right", render: (r) => devFileSize(r.size_bytes),
  },
  {
    key: "received", header: t("dev.colReceived"), sortKey: "received", sortFirst: "desc",
    render: (r) => formatTimestamp(r.received_at),
  },
];

export default function DeveloperBoInBox() {
  useT(); // re-render on a language switch
  const navigate = useNavigate();
  const identity = getCurrentIdentity();
  const session = useSessionStatus();
  const impersonating = !!session.data?.impersonation;
  const filters = useUrlFilterState({ q: "", kind: "", start: "", end: "" }, {
    pageSizeKey: "developer-boinbox",
    defaultSort: { key: "received", direction: "desc" },
  });
  const sort = filters.sort!;
  const list = useDevBoInBoxFiles({
    q: filters.params.q, kind: filters.params.kind,
    start: filters.params.start, end: filters.params.end,
    sort: sort.key, direction: sort.direction,
    page: filters.page, perPage: filters.perPage,
  }, impersonating);
  const data = list.data;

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
            <InfoTip text={t("dev.in.tip")} />
          </>
        }
        subtitle={t("dev.subtitle", {
          store: session.data?.store_name ?? "",
          id: identity?.store_id ?? "",
        })}
      />
      <DeveloperTabs />

      {data && (
        <KpiGrid>
          <KpiCard label={t("dev.kpiFiles")} value={fmtNumber(data.summary.files)} />
          <KpiCard label={t("dev.in.kind.item")} value={fmtNumber(data.summary.item)} />
          <KpiCard label={t("dev.in.kind.fuel_price")} value={fmtNumber(data.summary.fuel_price)} />
          <KpiCard
            label={t("dev.kpiLast")}
            value={formatTimestamp(data.summary.last_received_at)}
          />
        </KpiGrid>
      )}

      <Section title={t("dev.files")}>
        <Card>
          <DataTable
            toolbar={(
              <>
                <Input
                  type="search"
                  value={filters.draft.q ?? filters.params.q}
                  placeholder={t("dev.in.searchPlaceholder")}
                  aria-label={t("dev.searchLabel")}
                  onChange={(e) => filters.debounced("q", e.target.value)}
                />
                <Select
                  value={filters.params.kind}
                  aria-label={t("dev.kindLabel")}
                  onChange={(e) => filters.setParam("kind", e.target.value)}
                >
                  <option value="">{t("dev.kindAll")}</option>
                  {BOINBOX_KINDS.map((k) => (
                    <option key={k} value={k}>{boInBoxKindLabel(k)}</option>
                  ))}
                </Select>
                <DateInput
                  value={filters.params.start}
                  aria-label={t("dev.in.from")}
                  onChange={(e) => filters.setParam("start", e.target.value)}
                />
                <DateInput
                  value={filters.params.end}
                  aria-label={t("dev.in.to")}
                  onChange={(e) => filters.setParam("end", e.target.value)}
                />
              </>
            )}
            columns={columns()}
            rows={data?.rows}
            rowKey={(r) => r.id}
            onRowClick={(r) => navigate(`${HOME}/${r.id}`)}
            rowLabel={(r) => t("dev.openFile", { file: r.filename })}
            sort={sort}
            isLoading={list.isLoading || !session.data}
            isError={list.isError} error={list.error}
            onRetry={() => { void list.refetch(); }}
            errorMessage={t("dev.loadFailed")}
            emptyTitle={data?.summary.files === 0 ? t("dev.in.none") : t("dev.empty")}
            emptyBody={data?.summary.files === 0 ? t("dev.in.noneBody") : t("dev.in.emptyBody")}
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
