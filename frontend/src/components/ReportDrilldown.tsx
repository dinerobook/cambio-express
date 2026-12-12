import { useState, type ReactNode } from "react";

import {
  defaultStoreIds, useReportDrilldown,
  type AggregatedRow, type AggregatedTotals,
} from "../api/reportDrilldown";
import { downloadCsv, apiErrorMessage } from "../lib/api";
import { useReportPeriod, type ReportPeriod } from "../lib/useReportPeriod";
import {
  Button, Caret, DataTable, DateInput, Field, KpiCard, KpiGrid, PageHeader,
  PageShell, useToast, type DataColumn, type KpiTone,
} from "./ui";
import { PageCrumbs } from "./PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import {
  t, tn, useT, type MessageKey, type MessageVars, type PluralBase,
} from "../i18n";

// Every report drilldown — a store's and the platform's BI
// reports — is ONE screen (UI-STANDARDS §7 "Report drilldowns"): the
// title and trail, Print in the header, the KPI tiles, then the kit
// <DataTable> whose tool row holds From / To, the row count and the
// server's CSV. `ReportDrilldown` is that screen for the store
// report pages, which hand it keys (`rep.*`, `reportName.*`);
// `ReportDrilldownFrame` is the screen itself, which the platform BI
// page fills from its own endpoint. Row values are the server's and
// show as sent.

export interface KpiSpec {
  label: MessageKey;
  /** Placeholders in the label ("Above {amount}"). */
  labelVars?: MessageVars;
  tone?: "primary" | "neon" | "muted" | "warning" | "negative";
  // Extracted from totals.
  value: (totals: AggregatedTotals) => React.ReactNode;
}

export interface ColumnSpec {
  label: MessageKey;
  // Field name on the row OR a render function.
  field: keyof AggregatedRow | ((r: AggregatedRow) => React.ReactNode);
  align?: "left" | "right";
  mono?: boolean;
}

interface ReportDrilldownProps {
  // API path slug ("sales-by-company", "cashier-productivity", …).
  apiSlug: string;
  // Page title (the report's name in the registry, `reportName.*`).
  title: MessageKey;
  // The result count's noun ("3 companies"), a `.one` / `.other` pair.
  resultUnit: PluralBase;
  // KPI strip across the top.
  kpis: KpiSpec[];
  // Column config for the row table.
  columns: ColumnSpec[];
  // The server's CSV for this report (/api/v2/reports/<slug>.csv).
  // The period, store_ids and extraParams are added to it so the
  // file matches the view.
  csvUrl: string;
  // Back link target — /app/reports.
  backTo: string;
  // Extra query params for the API (e.g. `{sort_by: "count"}`).
  // The CSV link receives them too so the export matches the view.
  extraParams?: Record<string, string>;
  /** Rows that open to what they add up (a day's deposits). */
  rowDetails?: ReportRowDetails<AggregatedRow>;
}

export function ReportDrilldown({
  apiSlug, title, resultUnit, kpis, columns, csvUrl, backTo,
  extraParams, rowDetails,
}: ReportDrilldownProps) {
  useT(); // re-render on a language switch
  const period = useReportPeriod();
  const { from, to } = period;

  const storeIds = defaultStoreIds();
  const { data, isLoading, isError, error, refetch } = useReportDrilldown({
    apiSlug, from, to, storeIds, extraParams,
  });

  // The FastAPI CSV endpoint reads the same query params as the JSON
  // drilldown.
  const csvParams: Record<string, string> = { ...(extraParams ?? {}) };
  if (storeIds.length > 0) csvParams.store_ids = storeIds.join(",");

  return (
    <ReportDrilldownFrame<AggregatedRow>
      title={t(title)}
      crumbsUnder={backTo}
      period={period}
      resultUnit={resultUnit}
      kpis={data ? kpis.map((k) => ({
        key: k.label,
        label: t(k.label, k.labelVars),
        value: k.value(data.totals),
        tone: k.tone,
      })) : []}
      columns={columns.map((c) => ({
        key: c.label,
        header: t(c.label),
        align: c.align ?? (c.mono ? "right" : "left"),
        mono: c.mono,
        render: (r) => (typeof c.field === "function"
          ? c.field(r)
          : r[c.field]) as ReactNode,
      }))}
      rows={data?.rows}
      isLoading={isLoading}
      isError={isError}
      error={error}
      onRetry={() => { void refetch(); }}
      emptyTitle={storeIds.length === 0 ? t("rep.signIn") : undefined}
      csvUrl={csvUrl}
      csvParams={csvParams}
      rowDetails={rowDetails}
    />
  );
}

/** A report column: a kit DataTable column, plus `mono` for figures,
 *  dates and ids (drawn in the mono face). */
export type ReportColumn<Row> = DataColumn<Row> & { mono?: boolean };

/** A report row that opens to its own lines (UI-STANDARDS §7
 *  "Report drilldowns"): a click, Enter or Space on the row shows
 *  `render` in the table's full-width panel under it, the caret by
 *  the first value turns down, and several rows may be open at once
 *  so days can be read side by side. */
export interface ReportRowDetails<Row> {
  /** Stable id of the row (its day), kept while the period changes. */
  key: (row: Row) => string;
  /** Accessible name of the row ("Show the entries of 12/11/26"). */
  label: (row: Row) => string;
  render: (row: Row) => ReactNode;
}

/** One KPI tile, its label already in the person's language. */
export interface ReportKpi {
  key: string;
  label: string;
  value: ReactNode;
  tone?: KpiTone;
}

interface ReportDrilldownFrameProps<Row> {
  /** The page title, in the person's language. */
  title: string;
  /** The trail's parent (the report center the page opens from). */
  crumbsUnder?: string;
  period: ReportPeriod;
  /** The row count's noun ("3 companies"), a `.one` / `.other` pair. */
  resultUnit: PluralBase;
  kpis: ReportKpi[];
  columns: ReportColumn<Row>[];
  /** Undefined until the report has loaded. */
  rows: Row[] | undefined;
  isLoading: boolean;
  isError: boolean;
  error: unknown;
  onRetry: () => void;
  /** What an empty table says (default "No data in this period."). */
  emptyTitle?: string;
  /** The server's CSV of the same report. From / To and `csvParams`
   *  are added to it, so the file matches what is on screen. */
  csvUrl: string;
  csvParams?: Record<string, string>;
  /** Right a person needs to see Export CSV (any, when unset). */
  csvPerm?: string;
  /** Header controls beside Print (the BI page's view switch). */
  headerActions?: ReactNode;
  /** Shown between the KPI tiles and the table (a chart). */
  aboveTable?: ReactNode;
  /** False draws only the tool row, without the table. */
  showTable?: boolean;
  /** Rows that open to their own lines. */
  rowDetails?: ReportRowDetails<Row>;
}

/** The one report drilldown screen (see the top of this file). */
export function ReportDrilldownFrame<Row>({
  title, crumbsUnder, period, resultUnit, kpis, columns, rows,
  isLoading, isError, error, onRetry, emptyTitle, csvUrl, csvParams,
  csvPerm, headerActions, aboveTable, showTable = true, rowDetails,
}: ReportDrilldownFrameProps<Row>) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const [exporting, setExporting] = useState(false);
  const [openKeys, setOpenKeys] = useState<ReadonlySet<string>>(() => new Set());
  const isOpen = (r: Row) => rowDetails != null && openKeys.has(rowDetails.key(r));
  function toggle(r: Row) {
    if (!rowDetails) return;
    const k = rowDetails.key(r);
    setOpenKeys((cur) => {
      const next = new Set(cur);
      if (next.has(k)) next.delete(k); else next.add(k);
      return next;
    });
  }
  const { from, to, setFrom, setTo } = period;

  // The report CSV is the server's file (its own columns and
  // formatting), so it downloads from the endpoint rather than through
  // DataTable `exportCsv`, which writes the table's own columns.
  const csvHref = `${csvUrl}?${new URLSearchParams({ from, to, ...(csvParams ?? {}) }).toString()}`;
  async function exportCsv() {
    setExporting(true);
    try {
      await downloadCsv(csvHref, csvFilename(csvUrl, from, to));
    } catch (err) {
      toast({ tone: "error", message: apiErrorMessage(err, t("table.exportFailed")) });
    } finally {
      setExporting(false);
    }
  }

  const tools = (
    <>
      <Field label={t("rep.from")}>
        <DateInput value={from} onChange={(e) => setFrom(e.target.value)} />
      </Field>
      <Field label={t("rep.to")}>
        <DateInput value={to} onChange={(e) => setTo(e.target.value)} />
      </Field>
      {rows && (
        <span className="ds-filter-bar__note">
          {tn(resultUnit, rows.length, fmtNumber)}
        </span>
      )}
      <div className="ds-filter-bar__end">
        <Button
          tone="secondary" perm={csvPerm} busy={exporting}
          onClick={() => { void exportCsv(); }}
        >
          {t("rep.exportCsv")}
        </Button>
      </div>
    </>
  );

  return (
    <PageShell gap="1.25rem">
      <PageCrumbs under={crumbsUnder} current={title} />
      <PageHeader
        title={title}
        actions={(
          <>
            {headerActions}
            <Button tone="secondary" size="sm" onClick={() => window.print()}>
              {t("rep.print")}
            </Button>
          </>
        )}
      />

      {kpis.length > 0 && (
        <KpiGrid minWidth="180px">
          {kpis.map((k) => (
            <KpiCard key={k.key} label={k.label} value={k.value} tone={k.tone ?? "neutral"} />
          ))}
        </KpiGrid>
      )}

      {aboveTable}

      {showTable ? (
        <DataTable<Row>
          toolbar={tools}
          columns={columns.map(({ mono, ...c }, i) => {
            const plain = mono
              ? { ...c, render: (r: Row) => <span className="ds-mono">{c.render(r)}</span> }
              : c;
            // The caret sits by the first value of a row that opens.
            return rowDetails && i === 0
              ? {
                ...plain,
                render: (r: Row) => (
                  <span className="ds-inline-caret">
                    <Caret open={isOpen(r)} />
                    {plain.render(r)}
                  </span>
                ),
              }
              : plain;
          })}
          rows={rows}
          rowKey={(r, i) => (rowDetails ? rowDetails.key(r) : i)}
          onRowClick={rowDetails ? toggle : undefined}
          rowLabel={rowDetails?.label}
          expandedRow={rowDetails
            ? (r) => (isOpen(r) ? rowDetails.render(r) : null)
            : undefined}
          isLoading={isLoading}
          isError={isError}
          error={error}
          onRetry={onRetry}
          errorMessage={t("rep.loadFailed", {
            error: apiErrorMessage(error, t("rep.unknownError")),
          })}
          emptyTitle={emptyTitle ?? t("rep.noData")}
        />
      ) : (
        <div className="ds-filter-bar">{tools}</div>
      )}
    </PageShell>
  );
}

// Derive a filename from the CSV URL slug + period. Mirrors the
// `fname_prefix_<from>_<to>.csv` shape the backend's
// `Content-Disposition` header produces, but we generate it on
// the client so a slow network doesn't block the download UX.
function csvFilename(url: string, from: string, to: string): string {
  const path = url.split("?")[0];
  const slug = path.split("/").pop()?.replace(/\.csv$/, "") || "report";
  return `${slug}_${from}_${to}.csv`;
}
