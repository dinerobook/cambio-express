import {
  useProfitMonths, type DashboardPLMonth, type DashboardSummary, type SalesBlock,
  type TransferDay,
} from "../../api/dashboard";
import { tn, useT } from "../../i18n";
import { addDaysIso, formatMonthYear, formatShortDate, monthName } from "../../lib/datetime";
import { fmtMoney2, fmtNumber } from "../../lib/formatters";
import { MoneyChart } from "../MoneyChart";
import { RingChart } from "../RingChart";
import { AppLink, Empty, SegmentedControl } from "../ui";
import { DashCard } from "./DashCard";
import styles from "./dashboard.module.css";
import { companyParts, isEmptyMonth, todoOf } from "./figures";

// The cards everybody starts with (owner, 2027-01-01: "make it
// minimal"). Each is drawn from what the server sent for it.

export type Period = 7 | 15 | 30;

export function TransfersCard({ days, today, period, onPeriod }: {
  days: TransferDay[];
  today: string;
  period: Period;
  onPeriod: (next: Period) => void;
}) {
  const t = useT();
  const dates = Array.from({ length: period }, (_, i) => addDaysIso(today, i - period + 1));
  const sent = (date: string) => days.filter((d) => d.date === date);
  const byDay = dates.map((date) => sent(date).reduce((sum, d) => sum + d.total, 0));
  const title = t("dash.transfersLast", { n: fmtNumber(period) });
  const total = fmtMoney2(byDay.reduce((a, b) => a + b, 0));
  return (
    <DashCard
      title={title} figure={total}
      note={<span>
        {t("dash.today")} <strong>{fmtMoney2(byDay.at(-1))}</strong>{" "}
        {tn("dash.fromTransfers", sent(today).reduce((sum, d) => sum + d.count, 0), fmtNumber)}
      </span>}
      actions={
        <SegmentedControl
          aria-label={t("dash.period")} value={period} onChange={onPeriod}
          options={([7, 15, 30] as const).map((n) => ({
            value: n, label: t("dash.nDays", { n: fmtNumber(n) }),
          }))}
        />
      }
    >
      <MoneyChart
        label={`${title}: ${total}`} name={t("dash.sent")} height="17.5rem"
        labels={dates.map((d) => formatShortDate(d))} data={byDay}
      />
      <AppLink to="/transfers" className={`ds-link ${styles.open}`}>{t("dash.openTransfers")}</AppLink>
    </DashCard>
  );
}

export function CompaniesCard({ days, companies, today, period }: {
  days: TransferDay[];
  /** The store's companies in its own order: a company keeps its colour. */
  companies: string[];
  today: string;
  period: Period;
}) {
  const t = useT();
  const parts = companyParts(days, companies, addDaysIso(today, 1 - period), t("dash.otherCompanies"));
  return (
    <DashCard title={t("dash.byCompany")}>
      {parts.length === 0 ? <Empty>{t("dash.noneInPeriod")}</Empty> : (
        <RingChart
          parts={parts} caption={t("dash.lastDays", { n: fmtNumber(period) })}
          label={t("dash.byCompanyChart")}
        />
      )}
    </DashCard>
  );
}

export function SalesCard({ sales }: { sales: SalesBlock }) {
  const t = useT();
  return (
    <DashCard
      title={t("dash.salesThisMonth")} figure={fmtMoney2(sales.month_to_date)}
      note={<>
        <span>{t("dash.today")} <strong>{fmtMoney2(sales.today)}</strong></span>
        <span>{t("dash.yesterday")} <strong>{fmtMoney2(sales.yesterday)}</strong></span>
      </>}
    >
      {sales.trend.some((p) => p.amount > 0) && (
        <MoneyChart
          label={t("dash.dailySales14")} name={t("dash.sales")} height="13rem"
          labels={sales.trend.map((p) => formatShortDate(p.date))}
          data={sales.trend.map((p) => p.amount)}
        />
      )}
      <AppLink to="/store-book" className={`ds-link ${styles.open}`}>{t("dash.openDailyBook")}</AppLink>
    </DashCard>
  );
}

export function TodoCard({ d }: { d: DashboardSummary }) {
  const t = useT();
  const waiting = todoOf(d).filter((x) => x.n > 0);
  return (
    <DashCard title={t("dash.todo")}>
      {waiting.length === 0 ? <Empty>{t("dash.allDone")}</Empty> : (
        <ul className={styles.todo}>
          {waiting.map((x) => (
            <li key={x.to}>
              <AppLink to={x.to}>
                <span className={styles.count}>{fmtNumber(x.n)}</span>
                <span className={styles.todoWords}>{x.words}</span>
                <svg
                  className={styles.chevron} viewBox="0 0 24 24" fill="none" stroke="currentColor"
                  strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
                  aria-hidden="true" focusable="false"
                >
                  <path d="M9 6l6 6-6 6" />
                </svg>
              </AppLink>
            </li>
          ))}
        </ul>
      )}
    </DashCard>
  );
}

/** This month's live net profit beside the months before it, and one
 *  click into the P&L (owner, 2026-11-27). Money services have the
 *  Monthly P&L, Retail (`retail`) the Retail P&L, and a store with both
 *  has both cards (owner, 2026-12-30). */
export function ProfitCard({ pl, retail = false }: { pl: DashboardPLMonth; retail?: boolean }) {
  const t = useT();
  const past = useProfitMonths(retail ? "retail" : "monthly").data?.months ?? [];
  const empty = isEmptyMonth(pl);
  const title = t(retail ? "dash.plTile.retailLabel" : "dash.plTile.label", {
    month: formatMonthYear(pl.year, pl.month),
  });
  const months = [...past, { year: pl.year, month: pl.month, net_profit: empty ? null : pl.net_profit }];
  return (
    <DashCard
      split testId={retail ? "retail-pl-month-tile" : "pl-month-tile"}
      title={title}
      figure={empty ? t("dash.plTile.nothingYet") : fmtMoney2(pl.net_profit)}
      tone={empty ? "quiet" : pl.net_profit < 0 ? "negative" : undefined}
      note={<>
        {!empty && <>
          <span>
            {t(retail ? "dash.plTile.grossProfit" : "dash.plTile.income")}{" "}
            <strong>{fmtMoney2(pl.total_income)}</strong>
          </span>
          <span>{t("dash.plTile.expenses")} <strong>{fmtMoney2(pl.total_expenses)}</strong></span>
          {pl.days_entered > 0 && <span>{tn("dash.plTile.days", pl.days_entered, fmtNumber)}</span>}
        </>}
        <AppLink to={retail ? "/retail-pl" : "/monthly"} className={`ds-link ${styles.open}`}>
          {t("dash.plTile.open")}
        </AppLink>
      </>}
    >
      {past.some((m) => m.net_profit !== null) && (
        <div className={styles.chart}>
          <MoneyChart
            bars label={t("dash.profitByMonth")} name={t("dash.profit")} height="11rem"
            labels={months.map((m) => monthName(m.month, "short"))}
            data={months.map((m) => m.net_profit)}
          />
        </div>
      )}
    </DashCard>
  );
}
