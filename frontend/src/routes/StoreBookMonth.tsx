import { useStoreBookMonth } from "../api/storebook";
import {
  InfoTip,
  Card, ErrorState, KpiCard, KpiGrid,
  MonthCalendar, PageHeader, PageShell, PageSkeleton,
} from "../components/ui";
import { fmtMoney2 } from "../lib/formatters";
import { formatMonthYear, todayIso } from "../lib/datetime";
import { useBookMonth } from "../lib/useBookMonth";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";
import { PageCrumbs } from "../components/PageCrumbs";
import { StoreBookMonthStepper } from "../components/StoreBookMonthStepper";
import { StoreBookTabs } from "../components/StoreBookTabs";
import styles from "./StoreBookMonth.module.css";

// /app/store-book — the month calendar. One cell per day with its
// sales total and lock state; click through to the day sheet.
//
// With the register Daily book on, a day whose transactions and
// register day close both exist gets a separate ✓ / ✗ beside its
// number (owner, 2026-12-16, S4): do the day's transactions add up to
// the register's sales? The over / short pill stays as it is.
//
// A day's over / short is the one its day page shows.
// Every day with a sheet shows it, green when over or even, red when
// short, whatever is still missing on the day (owner, 2026-12-24).

export default function StoreBookMonth() {
  const t = useT();
  const book = useBookMonth();
  const { year, month } = book;
  const { data, isLoading, isError, refetch } =
    useStoreBookMonth(year, month);

  const byDate = new Map(
    (data?.rows ?? []).map((r) => [r.entry_date, r]),
  );
  const checks = new Map(
    (data?.sales_checks ?? []).map((c) => [c.entry_date, c]),
  );

  function checkFor(iso: string) {
    const c = checks.get(iso);
    if (!c) return undefined;
    const ok = c.transactions_cents === c.register_cents;
    return {
      ok,
      word: ok ? t("sbMonth.check.match") : t("sbMonth.check.differs"),
      detail: t("sbMonth.check.detail", {
        transactions: fmtMoney2(c.transactions_cents / 100),
        book: fmtMoney2(c.register_cents / 100),
        difference: fmtMoney2(Math.abs(c.transactions_cents - c.register_cents) / 100),
      }),
    };
  }

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={navWord("Daily book")}
        subtitle={formatMonthYear(year, month)}
        actions={<StoreBookMonthStepper book={book} />}
      />
      <StoreBookTabs />

      {data && (
        <KpiGrid>
          <KpiCard
            label={t("sbMonth.totalSales")}
            value={fmtMoney2(data.total_sales_cents / 100)}
          />
          <KpiCard
            label={t("sbMonth.totalFuel")}
            value={fmtMoney2(data.total_fuel_cents / 100)}
          />
        </KpiGrid>
      )}

      {isLoading && <PageSkeleton header={false} />}
      {isError && (
        <ErrorState
          message={t("sbMonth.loadFailed")}
          onRetry={() => { void refetch(); }}
        />
      )}

      {data && (
        <Card>
          <MonthCalendar
            year={year}
            month={month}
            today={todayIso()}
            hrefFor={(iso) => `/store-book/day?date=${iso}`}
            ariaLabelFor={(iso) => {
              // The link's name replaces its content for a screen
              // reader, so the day's figures are said in it too.
              const row = byDate.get(iso);
              const check = checkFor(iso);
              return [
                t("sbMonth.openDay", { date: iso }),
                row && `${t("sbMonth.overShortTitle")}: ${fmtMoney2(row.over_short_cents / 100)}`,
                check && `${check.word}: ${check.detail}`,
              ].filter(Boolean).join(". ");
            }}
            dayFor={(iso) => {
              const row = byDate.get(iso);
              const check = checkFor(iso);
              if (!row) return check ? { check } : undefined;
              return {
                hasData: true,
                locked: row.is_locked,
                primary: fmtMoney2(row.sales_cents / 100),
                variance: row.over_short_cents / 100,
                showZero: true,
                varianceTitle: t("sbMonth.overShortTitle"),
                check,
              };
            }}
          />
          {checks.size > 0 && (
            <p className={styles.checkNote}>
              {t("sbMonth.check.note")}
              <InfoTip text={t("sbMonth.check.tip")} />
            </p>
          )}
        </Card>
      )}

    </PageShell>
  );
}
