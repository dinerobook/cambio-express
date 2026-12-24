import { useEffect, useMemo } from "react";
import { useSearchParams } from "react-router-dom";

import {
  MONTHLY_GROUP_LABELS, MONTHLY_LINES, MONTHLY_SECTION_LABELS, MONTHLY_SOURCE_LABELS,
  autoFigureText, monthlyLineName, monthlyLineSource,
  useLoggedMonths, useMonthly, useMonthlyRange, type MonthlyCustomLine,
  type MonthlyGroup, type MonthlyLeftOut, type MonthlyLine, type MonthlyRow,
} from "../api/monthly";
import { DayLinks } from "../components/DayLinks";
import { Delta } from "../components/Delta";
import { ProfitSplit } from "../components/ProfitSplit";
import { PLTransactions } from "../components/PLTransactions";
import { ClosedMonthNotice, CloseMonthButton } from "../components/MonthClose";
import { MonthTally } from "../components/MonthTally";
import { PossibleDoublesNotice } from "./BankMatching";
import { StatementTable, type StatementRow } from "../components/StatementTable";
import { apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { hasPermission } from "../lib/permissions";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import {
  Alert, AppLink, ButtonLink, Card, DateRangePicker, Disclosure, Empty, EmptyState,
  ErrorState, InfoTip, Loading, PageHeader, KpiCard, KpiGrid, PageShell, PeriodStepper,
  Pill, Section, TabsBar, TabsButton,
  type PillTone,
} from "../components/ui";
import styles from "./Monthly.module.css";
import { monthName, shiftMonth, storeNow } from "../lib/datetime";
import {
  monthRange, rangeLabel, wholeMonth, type IsoRange,
} from "../lib/dateRanges";
import { PageCrumbs } from "../components/PageCrumbs";
import { t, tn, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";

// Monthly P&L at /app/monthly?year=Y&month=M, or any days at
// /app/monthly?from=YYYY-MM-DD&to=YYYY-MM-DD (the Period P&L, merged
// in on 2026-11-27 — Monthly INVARIANTS "Any date range"). One month
// is the full page (Edit, each line's rows); any other range is the same
// statement, read-only, from GET /monthly/range.
//
// Every figure is live: the server works the month out from both
// daily books, the bank feed and the return-check workflow on every
// read, so one day entered is enough for the month to show and a day
// entered later shows without anyone pressing Save (Monthly
// INVARIANTS.md "Daily feed"). Each line says where its figure comes
// from; lines at $0 are left out so the statement reads as what
// happened, not a form to fill in.

interface YearMonth { year: number; month: number; }

// Over/short is income (an over is the store's money). Money taken out
// (profit distributed, loans paid back) is not an expense: it reads
// below net profit. Cash carry forward is in neither total: a KPI.
const INCOME_LINES = MONTHLY_LINES.filter((l) => l.section === "Income");
const EXPENSE_LINES = MONTHLY_LINES.filter((l) => l.section === "Expenses");
const TAKEN_OUT_LINES = MONTHLY_LINES.filter(
  (l) => l.section === "Cash flow" && l.key !== "cash_carry_forward",
);

const SOURCE_TONES: Record<ReturnType<typeof monthlyLineSource>, PillTone> = {
  daily: "info", bank: "info", returns: "info", typed: "neutral",
};

/** "Nov 2026" / "nov 2026": the short month name in the person's
 *  language, then the year. */
function shortMonthYear(year: number, month: number): string {
  return `${monthName(month, "short")} ${year}`;
}

export default function Monthly() {
  useT(); // re-render on a language switch
  const identity = getCurrentIdentity();
  const [sp, setSP] = useSearchParams();
  const months = useLoggedMonths();

  const yearParam  = sp.get("year");
  const monthParam = sp.get("month");
  const fromParam = sp.get("from");
  const toParam = sp.get("to");
  // Any days other than one whole month: the read-only range view.
  const range = useMemo<IsoRange | null>(() => {
    const isoDay = /^\d{4}-\d{2}-\d{2}$/;
    return fromParam && toParam && isoDay.test(fromParam) && isoDay.test(toParam)
      && fromParam <= toParam && !wholeMonth({ from: fromParam, to: toParam })
      ? { from: fromParam, to: toParam } : null;
  }, [fromParam, toParam]);

  // Default on first paint: the most recent month with anything in
  // it, else the current month — never a blank page. A range that is
  // one whole month opens as that month (Edit, each line's rows).
  useEffect(() => {
    if (range) return;
    const asMonth = fromParam && toParam
      ? wholeMonth({ from: fromParam, to: toParam }) : null;
    if (asMonth) {
      setSP(new URLSearchParams({
        year: String(asMonth.year), month: String(asMonth.month),
      }), { replace: true });
      return;
    }
    if (yearParam && monthParam) return;
    const now = storeNow();
    const target = months.data?.months[0]
      ?? { year: now.getFullYear(), month: now.getMonth() + 1 };
    const params = new URLSearchParams(sp);
    params.set("year",  String(target.year));
    params.set("month", String(target.month));
    setSP(params, { replace: true });
  }, [range, fromParam, toParam, yearParam, monthParam, months.data, sp, setSP]);

  const year  = !range && yearParam ? Number(yearParam) : undefined;
  const month = !range && monthParam ? Number(monthParam) : undefined;
  const detail = useMonthly(year, month);
  const prev = year && month ? shiftMonth(year, month, -1) : undefined;
  const previous = useMonthly(prev?.year, prev?.month);
  const ranged = useMonthlyRange(range);

  function pickRange(next: IsoRange) {
    const asMonth = wholeMonth(next);
    setSP(new URLSearchParams(asMonth
      ? { year: String(asMonth.year), month: String(asMonth.month) }
      : { from: next.from, to: next.to }));
  }

  function goTo(ym: YearMonth) {
    const params = new URLSearchParams(sp);
    params.delete("from");
    params.delete("to");
    params.set("year", String(ym.year));
    params.set("month", String(ym.month));
    params.delete("page");
    setSP(params, { replace: true });
  }

  // A line opened to its rows (Monthly INVARIANTS "Transactions"), for
  // a store with `pl_transactions` on. It lists bank rows, so it needs
  // `bank_sync.read` too (the server refuses it without; an accountant
  // never has it).
  const canOpenLines = Boolean(detail.data?.transactions_enabled)
    && hasPermission("bank_sync", "read");
  const line = canOpenLines && detail.data?.report ? sp.get("line") ?? "" : "";
  // The month-end tally lists bank rows too: the same two boxes.
  const canTally = !!year && !!month && hasPermission("bank_sync", "read");
  const tallying = canTally && !line && sp.get("tab") === "tally";
  const closed = detail.data?.close ?? null;
  const statementHref = `/monthly?year=${year}&month=${month}`;
  const lineHref = canOpenLines && year && month
    ? (key: string) => `${statementHref}&line=${key}`
    : undefined;

  if (identity?.store_id == null) {
    return (
      <PageShell gap="1rem">
        <PageHeader title={navWord("Monthly P&L")} />
        <Empty>{t("pl.signInView")}</Empty>
      </PageShell>
    );
  }

  const monthLabel = range ? rangeLabel(range)
    : year && month ? shortMonthYear(year, month) : "—";
  const shown: IsoRange | null = range ?? (year && month ? monthRange(year, month) : null);

  return (
    <PageShell gap="1rem">

      <PageCrumbs under="/reports" current={navWord("Monthly P&L")} />

      <PageHeader
        title={navWord("Monthly P&L")}
        subtitle={<span className="ds-mono">{monthLabel}</span>}
        actions={(
          <div className={styles.actions}>
            {year && month && shown && (
              <PeriodStepper
                unit="month"
                onPrev={() => goTo(shiftMonth(year, month, -1))}
                onNext={() => goTo(shiftMonth(year, month, 1))}
              >
                <DateRangePicker value={shown} onChange={pickRange} aria-label={t("pl.period")} />
              </PeriodStepper>
            )}
            {range && (
              <DateRangePicker value={range} onChange={pickRange} aria-label={t("pl.period")} />
            )}
            <ButtonLink to="/account/categories" tone="secondary" size="sm">
              {t("pl.categoriesButton")}
            </ButtonLink>
            {year && month && detail.data?.can_close && !closed && (
              <CloseMonthButton year={year} month={month} label={monthLabel} />
            )}
            {year && month && !closed && (
              <ButtonLink
                to={`/monthly/edit?year=${year}&month=${month}`}
                tone="primary"
                size="sm"
              >
                {t("common.edit")}
              </ButtonLink>
            )}
          </div>
        )}
      />

      {range && (
        <RangeView
          range={range}
          query={ranged}
        />
      )}
      {canOpenLines && year && month && (
        <PossibleDoublesNotice month={`${year}-${String(month).padStart(2, "0")}`} />
      )}
      {canTally && !line && (
        <TabsBar>
          <TabsButton active={!tallying} onClick={() => setSP({ year: yearParam!, month: monthParam! })}>
            {t("tally.tabStatement")}
          </TabsButton>
          <TabsButton
            active={tallying}
            onClick={() => setSP({ year: yearParam!, month: monthParam!, tab: "tally" })}
          >
            {t("tally.tab")}
          </TabsButton>
        </TabsBar>
      )}
      {closed && year && month && (
        <ClosedMonthNotice
          year={year} month={month} label={monthLabel}
          close={closed} labels={detail.data?.labels ?? {}}
        />
      )}
      {tallying && <MonthTally year={year!} month={month!} />}
      {detail.isLoading && <Loading />}
      {detail.isError && (
        <ErrorState
          message={apiErrorMessage(detail.error, t("pl.loadFailed"))}
          onRetry={() => { void detail.refetch(); }}
        />
      )}
      {!tallying && detail.data?.report == null && !detail.isLoading && !detail.isError
        && year && month && (
        <Card>
          <EmptyState
            title={t("pl.nothingYet", { month: monthLabel })}
            body={t("pl.nothingYetBody")}
            cta={(
              <ButtonLink to="/daily" tone="secondary" size="sm">
                {t("pl.openDaily")}
              </ButtonLink>
            )}
          />
        </Card>
      )}
      {detail.data?.report && !line && !tallying && (
        <ReportContent
          r={detail.data.report}
          labels={detail.data.labels}
          previous={previous.data?.report ?? null}
          previousLabel={prev ? monthName(prev.month, "short") : ""}
          lineHref={lineHref}
          closed={closed != null}
        />
      )}
      {detail.data?.report && detail.data.owners && !line && !tallying && (
        <ProfitSplit
          key={`${year}-${month}`}
          owners={detail.data.owners} netProfit={detail.data.report.net_profit}
          closed={closed != null}
        />
      )}
      {line && detail.data && year && month && (
        <Section title={monthlyLineName(line, detail.data.labels[line])}>
          <p className={styles.status}>
            <AppLink to={statementHref}>{t("plTx.back")}</AppLink>
          </p>
          <PLTransactions
            key={line} year={year} month={month} line={line} labels={detail.data.labels}
          />
        </Section>
      )}
    </PageShell>
  );
}

/** Any days other than one month: the statement, read-only, with a
 *  note naming the typed figures a cut month leaves out. */
function RangeView({
  range, query,
}: {
  range: IsoRange;
  query: ReturnType<typeof useMonthlyRange>;
}) {
  useT();
  if (query.isLoading) return <Loading />;
  if (query.isError) {
    return (
      <ErrorState
        message={apiErrorMessage(query.error, t("pl.loadFailed"))}
        onRetry={() => { void query.refetch(); }}
      />
    );
  }
  const data = query.data;
  if (!data) return null;
  return (
    <>
      <Alert tone="info">
        {t("pl.rangeReadOnly", { range: rangeLabel(range) })}
      </Alert>
      {data.left_out.length > 0 && (
        <Alert tone="warning">
          <span className={styles.leftOutTitle}>{t("pl.rangeLeftOut")}</span>
          <ul className={styles.leftOut}>
            {data.left_out.map((x: MonthlyLeftOut) => (
              <li key={`${x.year}-${x.month}-${x.line}`}>
                {t("pl.rangeLeftOutLine", {
                  line: monthlyLineName(x.line, data.labels[x.line]),
                  amount: fmtMoney2(x.amount),
                  month: shortMonthYear(x.year, x.month),
                })}
              </li>
            ))}
          </ul>
        </Alert>
      )}
      <ReportContent
        r={data.report} labels={data.labels} previous={null} previousLabel=""
        readOnly
      />
    </>
  );
}

function ReportContent({
  r, labels, previous, previousLabel, lineHref, readOnly = false, closed = false,
}: {
  r: MonthlyRow;
  /** The store's own name per P&L column, from the server. */
  labels: Record<string, string>;
  previous: MonthlyRow | null;
  previousLabel: string;
  /** Where a line's rows are listed, for who may see them. */
  lineHref?: (key: string) => string;
  /** A date range: nothing here is edited, so no "add under Edit". */
  readOnly?: boolean;
  /** Its figures are kept, so they are not said to be live. */
  closed?: boolean;
}) {
  const margin = r.total_income > 0
    ? Math.round((r.net_profit / r.total_income) * 1000) / 10
    : null;
  const vsPrev = (now: number, before: number | undefined) =>
    previous && before !== undefined
      ? <Delta value={now - before} money suffix={t("pl.vsPrevious", { month: previousLabel })} />
      : undefined;

  return (
    <>
      {!closed && (
        <p className={styles.status}>
          <Pill tone="accent" dot>{t("pl.live")}</Pill>
          <span>
            {r.days_entered > 0
              ? tn("pl.builtFrom", r.days_entered, fmtNumber)
              : t("pl.noDays")}
            {!readOnly && !r.saved && r.days_entered > 0 && <InfoTip text={t("pl.addUnderEdit")} />}
          </span>
        </p>
      )}
      {(r.uncounted_days ?? []).length > 0 && (
        <div className={styles.uncounted}>
          {tn("pl.uncountedDays", r.uncounted_days.length, fmtNumber)}
          <DayLinks days={r.uncounted_days} to="/daily/edit" />
        </div>
      )}

      <KpiGrid minWidth="12rem">
        <KpiCard
          label={t("pl.totalIncome")}
          value={fmtMoney2(r.total_income)}
          tone="positive"
          sub={vsPrev(r.total_income, previous?.total_income)}
        />
        <KpiCard
          label={t("pl.totalExpenses")}
          value={fmtMoney2(r.total_expenses)}
          sub={vsPrev(r.total_expenses, previous?.total_expenses)}
        />
        <KpiCard
          label={t("pl.netProfit")}
          value={fmtMoney2(r.net_profit)}
          tone={r.net_profit >= 0 ? "positive" : "negative"}
          colorValue
          sub={(
            <span className={styles.subStack}>
              {margin != null && <span>{t("pl.ofIncome", { pct: margin })}</span>}
              {vsPrev(r.net_profit, previous?.net_profit)}
            </span>
          )}
        />
        {r.cash_carry_forward !== 0 && (
          <KpiCard
            label={t("pl.line.cash_carry_forward")}
            value={fmtMoney2(r.cash_carry_forward)}
          />
        )}
      </KpiGrid>

      <div className={styles.statements}>
        <Section title={t(MONTHLY_SECTION_LABELS.Income)}>
          <Statement
            r={r} labels={labels} lines={INCOME_LINES} lineHref={lineHref}
            custom={(r.custom_lines ?? []).filter((c) => c.section === "income")}
            total={r.total_income} totalLabel="pl.totalIncome"
          />
        </Section>
        <Section title={t(MONTHLY_SECTION_LABELS.Expenses)}>
          <Statement
            r={r} labels={labels} lines={EXPENSE_LINES} lineHref={lineHref}
            custom={(r.custom_lines ?? []).filter((c) => c.section === "expense")}
            total={r.total_expenses} totalLabel="pl.totalExpenses"
          />
        </Section>
      </div>

      <TakenOut r={r} labels={labels} />

      {r.notes && (
        <Section title={t("pl.notes")}>
          <Card>
            <p className={styles.notes}>{r.notes}</p>
          </Card>
        </Section>
      )}
    </>
  );
}

/** Net profit, less what the owners took out and the loans paid back:
 *  not an expense, so it never lowers what the store made. */
function TakenOut({ r, labels }: { r: MonthlyRow; labels: Record<string, string> }) {
  const t = useT();
  const shown = TAKEN_OUT_LINES.filter((l) => Number(r[l.key]) !== 0);
  if (shown.length === 0) return null;
  return (
    <Section title={t(MONTHLY_SECTION_LABELS["Cash flow"])} tip={t("pl.takenOutTip")}>
      <Card>
        <StatementTable
          empty=""
          rows={[
            { key: "net_profit", name: t("pl.netProfit"), amount: r.net_profit, strong: true },
            ...shown.map((l) => ({
              key: l.key as string,
              name: monthlyLineName(l.key, labels[l.key]),
              amount: -Number(r[l.key]),
            })),
          ]}
          total={Math.round((r.net_profit - (r.taken_out ?? 0)) * 100) / 100}
          totalLabel={t("pl.leftInBusiness")}
        />
      </Card>
    </Section>
  );
}

/** One sub-category's share, or its parent's own "other", inside a
 *  line opened with the kit caret. */
interface Part { key: string; name: string; amount: number }

/** The Returned checks line, opened: what came back, what was paid
 *  back, what is still owed, and the two that make the figure
 *  (written off less fees). Monthly INVARIANTS "Returned check
 *  gain/loss". */
function ReturnedChecksLine({ name, c }: {
  name: string; c: NonNullable<MonthlyRow["returned_checks"]>;
}) {
  const t = useT();
  const parts: [string, number][] = [
    [tn("pl.rcReturned", c.returned_count, fmtNumber), c.returned],
    [t("pl.rcPaidBack"), c.paid_back],
    [tn("pl.rcOwed", c.owed_count, fmtNumber), c.owed],
    [t("pl.rcWrittenOff"), c.written_off],
    [t("pl.rcFees"), -c.fees],
  ];
  return (
    <Disclosure summary={name}>
      <ul className={styles.parts}>
        {parts.map(([label, amount]) => (
          <li key={label}>
            <span>{label}</span>
            <span className={styles.amount}>{fmtMoney2(amount)}</span>
          </li>
        ))}
      </ul>
      <p className={styles.footnote}>
        <AppLink to="/return-checks">{t("pl.rcOpen")}</AppLink>
        <InfoTip text={t("pl.rcExplain")} />
      </p>
    </Disclosure>
  );
}

/** The lines of a group as one row, in the place of its first line,
 *  opened with the kit caret. A group with one line this month is just
 *  that line. */
function grouped(
  rows: StatementRow[], groupOf: Map<string, MonthlyGroup | undefined>,
): StatementRow[] {
  const members = new Map<MonthlyGroup, StatementRow[]>();
  for (const row of rows) {
    const g = groupOf.get(row.key);
    if (g) members.set(g, [...(members.get(g) ?? []), row]);
  }
  return rows.flatMap((row) => {
    const g = groupOf.get(row.key);
    const parts = g ? members.get(g) ?? [] : [];
    if (!g || parts.length < 2) return [row];
    if (parts[0] !== row) return [];
    const labels = new Set(parts.map((p) => p.source?.label));
    return [{
      key: `group_${g}`,
      amount: Math.round(parts.reduce((n, p) => n + p.amount, 0) * 100) / 100,
      // One pill only when every line comes from the same place.
      source: labels.size === 1 ? parts[0].source : undefined,
      name: (
        <Disclosure summary={t(MONTHLY_GROUP_LABELS[g])}>
          <ul className={styles.parts}>
            {parts.map((p) => (
              <li key={p.key}>
                <span>
                  {p.name}
                  {p.note && <span className="ds-muted"> · {p.note}</span>}
                </span>
                <span className={styles.amount}>{fmtMoney2(p.amount)}</span>
              </li>
            ))}
          </ul>
        </Disclosure>
      ),
    }];
  });
}

/** One half of the P&L as a statement: every line with a figure, a
 *  pill saying where it comes from, and the half's total. Lines at
 *  $0 are left out (a line that does not apply disappears rather
 *  than show $0); a footnote says how many.
 *
 *  A line with sub-categories (Setup → Categories) shows them added
 *  up, and opens with the kit caret to each one and the line's own
 *  "other". Built-in lines of one group ("Payroll") read as one row
 *  the same way, once two of them have a figure. Each still counts once
 *  in the total: the server's totals are the sum of the lines, and
 *  grouping only changes how they read. */
function Statement({
  r, labels, lines, custom = [], total, totalLabel, lineHref,
}: {
  r: MonthlyRow;
  labels: Record<string, string>;
  lines: MonthlyLine[];
  /** The store's own categories with a figure in this half
   *  (`pl_transactions`), fed from the bank. */
  custom?: MonthlyCustomLine[];
  total: number;
  totalLabel: MessageKey;
  lineHref?: (key: string) => string;
}) {
  const t = useT();
  // A person's own figure: what the line would read by itself is said
  // under it (Monthly INVARIANTS "The person's own figure").
  const isOwn = (key: string) => (r.own_lines ?? []).includes(key);
  const besides = (key: string) => {
    const auto = isOwn(key)
      ? (r.auto_figures ?? []).find((a) => a.line === key) : undefined;
    return auto ? autoFigureText(auto) : null;
  };
  const subsOf = (key: string) => custom.filter((c) => c.parent === key);
  const lineKeys = new Set(lines.map((l) => l.key as string));
  const topSlugs = new Set(custom.filter((c) => !c.parent).map((c) => c.slug));
  // A sub-category whose parent has nothing this month still shows,
  // under its parent's name.
  const orphanParents = [...new Map(
    custom
      .filter((c) => c.parent && !lineKeys.has(c.parent) && !topSlugs.has(c.parent))
      .map((c) => [c.parent, c.parent_name || c.parent] as const),
  )];
  const shown = lines.filter(
    // A bank line that came to nothing (a charge the bank gave back)
    // still shows: its rows are behind it.
    (l) => Number(r[l.key]) !== 0 || subsOf(l.key as string).length > 0
      || monthlyLineSource(r, l.key) === "bank" || isOwn(l.key)
      // A check that came back or was paid back shows even at $0, so
      // what was changed on Returned checks is seen here.
      || (l.key === "return_check_gl" && r.returned_checks != null),
  );
  const hidden = lines.filter((l) => !l.onlyInUse && !shown.includes(l)).length;
  const rows = [
    ...shown.map((l) => ({
      key: l.key as string,
      name: monthlyLineName(l.key, labels[l.key]),
      own: Number(r[l.key]),
      source: monthlyLineSource(r, l.key),
      note: l.key === "money_order_fees" && r.money_order_charges > 0
        ? tn("pl.moCharges", r.money_order_count, fmtNumber, {
          amount: fmtMoney2(r.money_order_charges),
        })
        : besides(l.key),
    })),
    ...custom.filter((c) => !c.parent).map((c) => ({
      key: c.slug, name: c.name, own: c.amount,
      source: isOwn(c.slug) ? "typed" as const : "bank" as const,
      note: besides(c.slug),
    })),
    ...orphanParents.map(([key, name]) => ({
      key, name, own: 0, source: "bank" as const, note: null,
    })),
  ];
  const nameLink = (key: string, name: string) => (
    lineHref ? (
      <AppLink to={lineHref(key)} title={t("plTx.openLine", { line: name })}>
        {name}
      </AppLink>
    ) : name
  );
  const groupOf = new Map(lines.map((l) => [l.key as string, l.group]));
  const statementRows: StatementRow[] = rows.map((row) => {
    const subs = subsOf(row.key);
    const parts: Part[] = [
      ...subs.map((c) => ({ key: c.slug, name: c.name, amount: c.amount })),
      ...(row.own !== 0 && subs.length > 0
        ? [{ key: row.key, name: t("pl.subOther", { name: row.name }), amount: row.own }]
        : []),
    ];
    return {
      key: row.key,
      // In cents, so the line reads exactly what it adds up to.
      amount: Math.round(
        (row.own + subs.reduce((n, c) => n + c.amount, 0)) * 100,
      ) / 100,
      note: row.note,
      source: {
        label: t(MONTHLY_SOURCE_LABELS[row.source]), tone: SOURCE_TONES[row.source],
      },
      name: row.key === "return_check_gl" && r.returned_checks
        && subs.length === 0 && !isOwn(row.key) ? (
        <ReturnedChecksLine name={row.name} c={r.returned_checks} />
      ) : subs.length === 0 ? nameLink(row.key, row.name) : (
        <Disclosure summary={row.name}>
          <ul className={styles.parts}>
            {parts.map((p) => (
              <li key={p.key}>
                <span>
                  {nameLink(p.key, p.name)}
                  {p.key !== row.key && besides(p.key) && (
                    <span className="ds-muted"> · {besides(p.key)}</span>
                  )}
                </span>
                <span className={styles.amount}>{fmtMoney2(p.amount)}</span>
              </li>
            ))}
          </ul>
        </Disclosure>
      ),
    };
  });
  return (
    <Card>
      <StatementTable
        empty={t("pl.nothingThisMonth")}
        total={total}
        totalLabel={t(totalLabel)}
        rows={grouped(statementRows, groupOf)}
      />
      {hidden > 0 && (
        <p className={styles.footnote}>
          {tn("pl.hiddenLines", hidden, fmtNumber)}
        </p>
      )}
    </Card>
  );
}
