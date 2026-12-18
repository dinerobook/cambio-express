import { useState } from "react";

import {
  Accordion, ButtonLink, Input, PageHeader, Pill, EmptyState, ErrorState, Loading, PageShell,
} from "./ui";
import { PageCrumbs } from "./PageCrumbs";
import { ApiError, apiErrorMessage } from "../lib/api";
import styles from "./ReportCenter.module.css";
import { t, useLanguage, type MessageKey } from "../i18n";
import { en } from "../i18n/en";

// Shared report-center used by /app/reports. Renders a search box in
// the PageHeader actions slot + one card per category with report rows
// inside.

export interface ReportRow {
  key: string;
  label: string;
  description: string;
  url: string | null;
  status: string;  // "ready" | "coming_soon"
}

export interface ReportCategoryRow {
  key: string;
  label: string;
  icon: string;  // inline stroke SVG
  reports: ReportRow[];
}

/** A registry word in the person's language. The registry is server
 *  text; a key we ship words for (`reportCat.<key>`,
 *  `reportName.<key>`, `reportDesc.<key>`) is translated, a key we
 *  don't (a report added server-side first) shows as sent. */
function registryWord(key: string, sent: string): string {
  return Object.hasOwn(en, key) ? t(key as MessageKey) : sent;
}

const catLabel = (c: ReportCategoryRow) =>
  registryWord(`reportCat.${c.key}`, c.label);
const reportLabel = (r: ReportRow) =>
  registryWord(`reportName.${r.key}`, r.label);
const reportDescription = (r: ReportRow) =>
  registryWord(`reportDesc.${r.key}`, r.description);

export default function ReportCenter({
  title, categories,
}: {
  /** The page's sidebar name ("MSB reports", "Cross-store reports"…). */
  title: string;
  categories: ReportCategoryRow[];
}) {
  const [query, setQuery] = useState("");
  useLanguage(); // re-render on a language switch

  // Worked out on every render (a few dozen rows): the search reads
  // the words on screen, which change with the language.
  const filtered = (() => {
    const q = query.trim().toLowerCase();
    if (!q) {
      return categories.map((c) => ({ ...c, hits: c.reports.length }));
    }
    return categories.map((c) => {
      const hits = c.reports.filter((r) =>
        reportLabel(r).toLowerCase().includes(q)
        || reportDescription(r).toLowerCase().includes(q),
      );
      return { ...c, reports: hits, hits: hits.length };
    }).filter((c) => c.hits > 0);
  })();

  const anyVisible = filtered.length > 0;
  // A short list (Store reports: six reports in four groups) opens
  // every group, so a report is one click away instead of two.
  const fewReports = categories.reduce((n, c) => n + c.reports.length, 0) <= SHOW_ALL_UP_TO;

  return (
    <section>
      <PageHeader
        title={title}
        actions={(
          <div className={styles.searchBox}>
            <Input
              type="search"
              placeholder={t("reports.search")}
              autoComplete="off"
              aria-label={t("reports.searchAria")}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
        )}
      />

      {!anyVisible && (
        <EmptyState title={t("reports.noMatch")} />
      )}

      <div className={styles.catGrid}>
        {filtered.map((cat) => (
          <CategoryCard
            key={cat.key} cat={cat}
            forceOpen={!!query.trim() && cat.hits > 0}
            startOpen={fewReports}
          />
        ))}
      </div>
    </section>
  );
}


/** At most this many reports in all, every group starts open. */
const SHOW_ALL_UP_TO = 12;


function CategoryCard({
  cat, forceOpen, startOpen,
}: {
  cat: ReportCategoryRow & { hits?: number };
  forceOpen: boolean;
  startOpen: boolean;
}) {
  return (
    <Accordion
      open={forceOpen}
      defaultOpen={startOpen}
      icon={<span dangerouslySetInnerHTML={{ __html: cat.icon }} />}
      title={catLabel(cat)}
      meta={<Pill tone="neutral">{cat.reports.length}</Pill>}
    >
      {cat.reports.map((r) => <ReportRowView key={r.key} report={r} />)}
    </Accordion>
  );
}


function ReportRowView({ report }: { report: ReportRow }) {
  const ready = report.status === "ready" && !!report.url;
  return (
    <div className={styles.row}>
      <div className={styles.rowBody}>
        <div className={styles.rowName}>{reportLabel(report)}</div>
        <div className={styles.rowDesc}>{reportDescription(report)}</div>
      </div>
      <div>
        {ready
          ? <ButtonLink to={report.url ?? "#"} size="sm">{t("reports.view")}</ButtonLink>
          : <Pill tone="info">{t("reports.comingSoon")}</Pill>}
      </div>
    </div>
  );
}

/** A whole report-center page: trail, loading, the error (a 403 means
 *  the person is outside the list's scope and gets no retry), then the
 *  center. The store and platform report pages were hand copies of
 *  this; each now names only its title, its list and its two
 *  messages. */
export function ReportCenterPage({
  title, list, scopeMessage, failedMessage,
}: {
  title: string;
  list: {
    data?: { categories: ReportCategoryRow[] };
    isLoading: boolean;
    isError: boolean;
    error: unknown;
    refetch: () => unknown;
  };
  /** Shown on a 403: signed in outside this list's scope. */
  scopeMessage: string;
  /** Any other failure, given the server's reason ("" if none). */
  failedMessage: (reason: string) => string;
}) {
  useLanguage(); // re-render on a language switch
  const { data, isLoading, isError, error, refetch } = list;
  if (isLoading) {
    return (
      <PageShell>
        <PageCrumbs />
        <PageHeader title={title} />
        <Loading />
      </PageShell>
    );
  }
  if (isError || !data) {
    const forbidden = error instanceof ApiError && error.status === 403;
    return (
      <PageShell>
        <PageCrumbs />
        <PageHeader title={title} />
        <ErrorState
          message={forbidden ? scopeMessage : failedMessage(apiErrorMessage(error, "")).trim()}
          onRetry={forbidden ? undefined : () => { void refetch(); }}
        />
      </PageShell>
    );
  }
  return (
    <PageShell>
      <PageCrumbs />
      <ReportCenter title={title} categories={data.categories} />
    </PageShell>
  );
}
