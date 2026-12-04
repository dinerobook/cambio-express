import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import {
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Filler,
  LinearScale,
  LineElement,
  PointElement,
  Tooltip,
} from "chart.js";
import { Bar, Line } from "react-chartjs-2";

import { usePlatformReport } from "../../api/reportDrilldown";
import { chartSeries, countChartOptions, moneyChartOptions, seriesFill } from "../../lib/chartOptions";
import { Card, SegmentedControl } from "../../components/ui";
import {
  ReportDrilldownFrame, type ReportColumn, type ReportKpi,
} from "../../components/ReportDrilldown";
import { useReportPeriod } from "../../lib/useReportPeriod";
import styles from "./SuperadminBIDrilldown.module.css";
import { t as translate, useT, type MessageKey } from "../../i18n";

ChartJS.register(
  CategoryScale, LinearScale, PointElement, LineElement,
  BarElement, Filler, Tooltip,
);

// Every platform BI report, drawn by the shared report drilldown
// (`ReportDrilldownFrame`, the screen every store and owner report
// uses). This page only fills it: it reads the `{rows, totals}`
// envelope from /api/v2/superadmin/reports/<slug> and derives the
// KPIs from totals and the columns from the first row, so one page
// serves every slug (20 reports, no wrapper per report).
//
// Chart auto-detection
// --------------------
// We render a Line or Bar chart above the table when the row shape
// permits it:
//   - Line: first row has a date-like identity key (date / month /
//           period / day / bucket-of-dates). x = identity, y =
//           first numeric column. Good for trends (signup-funnel,
//           dau-mau, churn-cohort, login-activity).
//   - Bar:  no date key but a single string identity column +
//           single numeric value column. Good for categorical
//           breakdowns (active-stores-by-plan, mrr-arr, payouts,
//           bank-sync-adoption).
//   - Skip: <2 or >40 rows (too cluttered or too sparse), or
//           ambiguous shapes. Falls through to table-only render.
//
// Per-report title comes from `TITLE_KEYS`. Anything not in the
// lookup falls back to a humanized slug. Column and total names are
// the server's field names, humanized: they stay as sent.

// URL slug → the report center's `reportName.<key>`, so a report
// reads the same name in the list and on its own page.
const TITLE_KEYS: Record<string, MessageKey> = {
  "active-stores-by-plan":   "reportName.active_stores_by_plan",
  "signup-funnel":           "reportName.signup_funnel",
  "login-activity":          "reportName.login_activity",
  "mrr-arr":                 "reportName.mrr_arr",
  "churn-cohort":            "reportName.churn",
  "conversion-rate":         "reportName.conversion_rate",
  "time-to-convert":         "reportName.time_to_convert",
  "trial-expiry-timing":     "reportName.trial_expiry_timing",
  "bank-sync-adoption":      "reportName.bank_sync_adoption",
  "tv-display-adoption":     "reportName.tv_display_adoption",
  "owner-adoption":          "reportName.owner_adoption",
  "passkey-adoption":        "reportName.passkey_adoption",
  "password-resets":         "reportName.password_resets",
  "suspended-stores":        "reportName.suspended_stores",
  "retention-queue":         "reportName.retention_queue",
  "refunds":                 "reportName.refunds",
  "failed-payments":         "reportName.failed_payments",
  "payouts":                 "reportName.payouts",
  "dau-mau":                 "reportName.dau_mau",
  "webhook-health":          "reportName.webhook_health",
};

type Row = Record<string, unknown>;

type ViewMode = "both" | "chart" | "table";

const VIEW_MODE_KEY_PREFIX = "dinerobook.bi.view-mode.";

function loadViewMode(slug: string): ViewMode {
  try {
    const v = localStorage.getItem(VIEW_MODE_KEY_PREFIX + slug);
    if (v === "chart" || v === "table" || v === "both") return v;
  } catch {
    /* localStorage blocked (private mode etc.) — fall through */
  }
  return "both";
}

function saveViewMode(slug: string, mode: ViewMode): void {
  try {
    localStorage.setItem(VIEW_MODE_KEY_PREFIX + slug, mode);
  } catch {
    /* localStorage blocked — silently ignore */
  }
}

export default function SuperadminBIDrilldown() {
  const { slug } = useParams<{ slug: string }>();
  if (!slug) return null;
  // Keyed by slug so the remembered view mode reloads per report.
  return <BIReport key={slug} slug={slug} />;
}

function BIReport({ slug }: { slug: string }) {
  const t = useT();
  const period = useReportPeriod();
  const { data, isLoading, isError, error, refetch } = usePlatformReport(
    slug, period.from, period.to,
  );
  const [viewMode, setViewMode] = useState<ViewMode>(() => loadViewMode(slug));

  useEffect(() => {
    saveViewMode(slug, viewMode);
  }, [slug, viewMode]);

  const title = Object.hasOwn(TITLE_KEYS, slug) ? t(TITLE_KEYS[slug]) : humanize(slug);
  const rows = data?.rows;
  const totals = data?.totals ?? {};
  const kpis: ReportKpi[] = Object.keys(totals)
    .filter(k => k !== "current_label" && k !== "prior_label")
    .map(k => ({ key: k, label: humanize(k), value: fmtValue(totals[k]) }));
  const first = rows?.[0];
  const columns: ReportColumn<Row>[] = first
    ? Object.keys(first).map(k => {
        const numeric = isNumericKey(k, first);
        return {
          key: k,
          header: humanize(k),
          align: numeric ? "right" : "left",
          mono: numeric,
          render: r => fmtCell(k, r[k]),
        };
      })
    : [];

  // No chart possible → the switch is hidden and the table always shows.
  const chartable = rows != null && detectChart(rows) != null;
  const mode: ViewMode = chartable ? viewMode : "table";

  return (
    <ReportDrilldownFrame<Row>
      title={title}
      period={period}
      resultUnit="saBI.rows"
      kpis={kpis}
      columns={columns}
      rows={rows}
      isLoading={isLoading}
      isError={isError}
      error={error}
      onRetry={() => { void refetch(); }}
      csvUrl={`/api/v2/superadmin/reports/${slug}.csv`}
      csvPerm="sa_reports_export.update"
      headerActions={chartable && (
        <SegmentedControl<ViewMode>
          aria-label={t("saBI.viewMode")}
          value={viewMode}
          onChange={setViewMode}
          options={[
            { value: "chart", label: t("saBI.chart") },
            { value: "table", label: t("saBI.table") },
            { value: "both",  label: t("saBI.both") },
          ]}
        />
      )}
      aboveTable={rows && mode !== "table" && <ChartBlock rows={rows} title={title} />}
      showTable={mode !== "chart"}
    />
  );
}

function isNumericKey(key: string, sample: Row): boolean {
  // A column is numeric when the first row's value is a number, so a
  // fallback string "—" further down still sits in a numeric column.
  return typeof sample[key] === "number";
}

// ── Chart detection + rendering ──────────────────────────────

const DATE_KEYS = new Set([
  "date", "month", "period", "day", "bucket", "week", "year",
]);
const MONEY_KEY_RE = /amount|sent|revenue|fee|mrr|arr|payout|refund|charge/i;

interface ChartPlan {
  kind: "line" | "bar";
  xKey: string;
  yKey: string;
  yLabel: string;
  yIsMoney: boolean;
}

function detectChart(rows: Row[]): ChartPlan | null {
  if (rows.length < 2 || rows.length > 40) return null;
  const first = rows[0];
  const keys = Object.keys(first);

  // Find a numeric column for the Y axis — prefer 'amount' / 'count'
  // / 'value' over arbitrary numeric keys.
  const numericKeys = keys.filter(k => typeof first[k] === "number");
  if (numericKeys.length === 0) return null;
  const yKey =
    numericKeys.find(k => /count|total/i.test(k))
    ?? numericKeys.find(k => MONEY_KEY_RE.test(k))
    ?? numericKeys[0];

  // Date-keyed → Line chart.
  const dateKey = keys.find(k =>
    DATE_KEYS.has(k.toLowerCase())
    || /^date|date$|^month$|^period$|^day$/i.test(k),
  );
  if (dateKey && typeof first[dateKey] !== "number") {
    return {
      kind: "line",
      xKey: dateKey,
      yKey,
      yLabel: humanize(yKey),
      yIsMoney: MONEY_KEY_RE.test(yKey),
    };
  }

  // Otherwise pick a string column for the X axis → Bar.
  const stringKey = keys.find(k => typeof first[k] === "string");
  if (stringKey) {
    return {
      kind: "bar",
      xKey: stringKey,
      yKey,
      yLabel: humanize(yKey),
      yIsMoney: MONEY_KEY_RE.test(yKey),
    };
  }
  return null;
}

function ChartBlock({
  rows, title,
}: {
  rows: Row[];
  title: string;
}) {
  const plan = detectChart(rows);
  if (!plan) return null;

  const labels = rows.map(r => String(r[plan.xKey] ?? ""));
  const series = rows.map(r => Number(r[plan.yKey] ?? 0));

  const data = {
    labels,
    datasets: [{
      label: plan.yLabel,
      data: series,
      borderColor: chartSeries().accent,
      backgroundColor: plan.kind === "line"
        ? seriesFill("positive", 0.12)
        : seriesFill("positive", 0.55),
      fill: plan.kind === "line",
      tension: 0.25,
      pointRadius: 0,
      pointHoverRadius: 4,
    }],
  };

  // chart.js types the options prop strictly per chart variant
  // (`ChartOptions<"line">` vs `ChartOptions<"bar">`). The runtime
  // shape we return is identical for both, so we resolve the right
  // generic at each call site rather than the helper trying to
  // pick a union.
  const lineOpts = plan.yIsMoney
    ? moneyChartOptions<"line">(plan.yLabel)
    : countChartOptions<"line">(plan.yLabel);
  const barOpts = plan.yIsMoney
    ? moneyChartOptions<"bar">(plan.yLabel)
    : countChartOptions<"bar">(plan.yLabel);

  return (
    <Card padding="1.25rem">
      <div aria-label={translate("saBI.chartLabel", { title })} className={styles.chart}>
        {plan.kind === "line"
          ? <Line data={data} options={lineOpts} />
          : <Bar  data={data} options={barOpts} />
        }
      </div>
    </Card>
  );
}

function fmtValue(v: unknown): string {
  if (v == null) return "—";
  if (typeof v === "number") {
    // Money-ish — single number; print 2-decimal if non-integer.
    if (Number.isInteger(v)) return v.toLocaleString();
    return v.toLocaleString(undefined, {
      minimumFractionDigits: 2, maximumFractionDigits: 2,
    });
  }
  if (typeof v === "string") return v;
  return JSON.stringify(v);
}

function fmtCell(key: string, v: unknown): React.ReactNode {
  if (v == null) return "—";
  if (typeof v === "number") {
    // Detect money keys by name and prepend $.
    const looksMoney = /amount|sent|revenue|fee|mrr|arr|payout|refund/i.test(key);
    const isPercent  = /pct|percent|rate|fraction/i.test(key);
    const formatted = Number.isInteger(v)
      ? v.toLocaleString()
      : v.toLocaleString(undefined, {
          minimumFractionDigits: 2, maximumFractionDigits: 2,
        });
    if (looksMoney) return `$${formatted}`;
    if (isPercent) return `${(v * (v <= 1 ? 100 : 1)).toFixed(1)}%`;
    return formatted;
  }
  if (typeof v === "string") return v;
  return JSON.stringify(v);
}

function humanize(s: string): string {
  return s
    .replace(/[_-]/g, " ")
    .replace(/\bmrr\b/gi, "MRR")
    .replace(/\barr\b/gi, "ARR")
    .replace(/\bdau\b/gi, "DAU")
    .replace(/\bmau\b/gi, "MAU")
    .replace(/\b\w/g, c => c.toUpperCase());
}
