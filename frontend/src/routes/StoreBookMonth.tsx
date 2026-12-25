import { useSearchParams } from "react-router-dom";

import { useStoreBookMonth } from "../api/storebook";
import {
  InfoTip,
  Card, ErrorState, KpiCard, KpiGrid,
  MonthCalendar, PageHeader, PageShell, PageSkeleton, PeriodStepper, Select,
} from "../components/ui";
import { fmtMoney2, fmtQuantity } from "../lib/formatters";
import {
  formatMonthYear, monthName, shiftMonth, storeNow, todayIso,
} from "../lib/datetime";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";
import { PageCrumbs } from "../components/PageCrumbs";
import styles from "./StoreBookMonth.module.css";

// /app/store-book — the month calendar. One cell per day with its
// sales total and lock state; click through to the day sheet.
//
// With the register Daily book on, a day whose transactions and
// register day close both exist gets a separate ✓ / ✗ beside its
// number (owner, 2026-12-16, S4): do the day's transactions add up to
// the register's sales? The over / short pill stays as it is.
//
// A day's over / short is the one its day page shows: the sheet's own
// plus the Lottery day sheet's (`lottery_over_short_cents`, owner 8j).
// Every day with a sheet shows it, green when over or even, red when
// short, whatever is still missing on the day (owner, 2026-12-24).

export default function StoreBookMonth() {
  const t = useT();
  const [sp, setSP] = useSearchParams();
  const now = storeNow();
  // A month nobody can show ("2026-12", 13) opens this one.
  const askedYear = Number(sp.get("year"));
  const askedMonth = Number(sp.get("month"));
  const year = askedYear >= 2000 && askedYear < 2100
    ? Math.trunc(askedYear) : now.getFullYear();
  const month = Number.isInteger(askedMonth) && askedMonth >= 1 && askedMonth <= 12
    ? askedMonth : now.getMonth() + 1;

  const { data, isLoading, isError, refetch } =
    useStoreBookMonth(year, month);

  function goToMonth(y: number, m: number) {
    const next = new URLSearchParams(sp);
    next.set("year", String(y));
    next.set("month", String(m));
    setSP(next, { replace: true });
  }

  function shift(delta: number) {
    const next = shiftMonth(year, month, delta);
    goToMonth(next.year, next.month);
  }

  const byDate = new Map(
    (data?.rows ?? []).map((r) => [r.entry_date, r]),
  );
  const checks = new Map(
    (data?.sales_checks ?? []).map((c) => [c.entry_date, c]),
  );

  /** Dollars. */
  function overShortFor(row: { over_short_cents: number; lottery_over_short_cents?: number | null }) {
    return (row.over_short_cents + (row.lottery_over_short_cents ?? 0)) / 100;
  }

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
        actions={
          <PeriodStepper
            unit="month"
            onPrev={() => shift(-1)}
            onNext={() => shift(1)}
          >
            <Select
              aria-label={t("sbMonth.month")}
              value={month}
              onChange={(e) => goToMonth(year, Number(e.target.value))}
              style={{ width: "auto" }}
            >
              {Array.from({ length: 12 }, (_, i) => (
                <option key={i + 1} value={i + 1}>{monthName(i + 1)}</option>
              ))}
            </Select>
            {/* A year of its own: last year's month is one pick away,
                not twelve "Previous month" clicks (owner audit,
                2026-12-17). */}
            <Select
              aria-label={t("sbMonth.year")}
              value={year}
              onChange={(e) => goToMonth(Number(e.target.value), month)}
              style={{ width: "auto" }}
            >
              {yearChoices(year).map((y) => (
                <option key={y} value={y}>{y}</option>
              ))}
            </Select>
          </PeriodStepper>
        }
      />

      {data && (
        <KpiGrid>
          <KpiCard
            label={t("sbMonth.totalSales")}
            value={fmtMoney2(data.total_sales_cents / 100)}
          />
          <KpiCard
            label={t("sbMonth.totalGallons")}
            // Gallons keep their thousandths (fmtNumber would round).
            value={fmtQuantity(data.total_fuel_gallons)}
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
                row && `${t("sbMonth.overShortTitle")}: ${fmtMoney2(overShortFor(row))}`,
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
                variance: overShortFor(row),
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


/** The years the picker offers: the last six up to this one, and the
 *  shown year even when it is outside them (a link can point anywhere). */
function yearChoices(shown: number): number[] {
  const now = new Date().getFullYear();
  const years = new Set<number>([shown]);
  for (let y = now; y >= now - 5; y -= 1) years.add(y);
  return [...years].sort((a, b) => b - a);
}
