import { Link } from "react-router-dom";

import { daysInMonth, isoDate, weekdayNamesShort } from "../../lib/datetime";
import { useT } from "../../i18n";
import { CrossIcon } from "./CrossIcon";
import styles from "./MonthCalendar.module.css";

/** A month grid of days, each linking to that day's page.
 *
 *  Both daily books render one of these — the MSB cash ledger and
 *  the store daily book — so the grid math, the containment rules
 *  and the today / locked / has-data styling live here once
 *  instead of being reimplemented per page.
 *
 *  Callers supply only what a day CONTAINS, via `dayFor`; the
 *  calendar owns how a day looks.
 *
 *  The containment is load-bearing, not incidental. A seven-column
 *  grid makes each cell far narrower than any `vw`-based guess, so
 *  cells are inline-size containers and the money text sizes
 *  against the CELL. Without that (plus `min-width: 0` so flex
 *  children can shrink at all, and an explicit `box-sizing` on the
 *  variance pill — the app shell has no global border-box reset) a
 *  six-figure day paints straight through the cell border into the
 *  next one. That was a real reported bug; the fix belongs here so
 *  the next calendar inherits it.
 */
export interface MonthCalendarDay {
  /** Primary figure, already formatted (e.g. "$1,296"). */
  primary?: string;
  /** Variance in DOLLARS. A non-zero value renders the +/- pill,
   *  tinted by sign. Pass 0 or omit for no pill. */
  variance?: number;
  /** Shows the pill for a variance of 0 too, in green ("$0.00"): the
   *  day balances. Without it an even day has no pill. */
  showZero?: boolean;
  /** Renders the lock mark and a dashed border. */
  locked?: boolean;
  /** Tints the cell as "this day has something in it". */
  hasData?: boolean;
  /** Tooltip for the variance pill. */
  varianceTitle?: string;
  /** Said in the pill's place when there is no variance to show yet
   *  ("Not counted"). No colour: it is not a figure. */
  note?: string;
  /** A separate check mark beside the day number (the Daily book's
   *  "do the transactions add up to the register's sales?"): ✓ with
   *  `okWord` when `ok`, ✗ with `badWord` when not. `detail` is said
   *  on hover and read out with the mark; the symbol and the word carry
   *  the meaning, the colour only repeats it. */
  check?: { ok: boolean; word: string; detail: string };
}


/** Key to the calendar's cell states. Lives here rather than on a
 *  page because it describes MonthCalendar's own visual language —
 *  if a cell state changes, the legend that explains it is right
 *  next to it. */
export function MonthCalendarLegend() {
  const t = useT();
  return (
    <div className={styles.legend}>
      <span className={styles.legendItem}>
        <span className={`${styles.swatch} ${styles.isToday}`} />
        {t("calendar.today")}
      </span>
      <span className={styles.legendItem}>
        <span className={`${styles.swatch} ${styles.hasData}`} />
        {t("calendar.hasEntry")}
      </span>
      <span className={styles.legendItem}>
        <span className={`${styles.swatch} ${styles.isLocked}`} />
        {t("calendar.locked")}
      </span>
      <span className={styles.legendItem}>
        <span className={styles.swatch} />
        {t("calendar.noEntry")}
      </span>
    </div>
  );
}

export function MonthCalendar({
  year, month, today, dayFor, hrefFor, ariaLabelFor,
}: {
  year: number;
  /** 1-12. Callers work in human months; the Date maths is here. */
  month: number;
  /** ISO date to highlight as today, if it falls in this month. */
  today?: string;
  dayFor: (iso: string) => MonthCalendarDay | undefined;
  /** Where a day cell leads. Return null for a cell that should
   *  render as a plain tile — the caller decides from lib/access
   *  whether the person can open the editor. */
  hrefFor: (iso: string) => string | null;
  ariaLabelFor?: (iso: string) => string;
}) {
  const t = useT();
  const firstWeekday = new Date(year, month - 1, 1).getDay();
  const total = daysInMonth(year, month);

  // Leading blanks so the 1st lands on its weekday, then trailing
  // blanks to complete the final week — a ragged last row makes the
  // grid look broken rather than finished.
  const cells: (number | null)[] = [];
  for (let i = 0; i < firstWeekday; i++) cells.push(null);
  for (let d = 1; d <= total; d++) cells.push(d);
  while (cells.length % 7 !== 0) cells.push(null);

  return (
    <div>
      <div className={styles.weekHeader}>
        {weekdayNamesShort().map((d, i) => (
          <div key={i} className={styles.weekHeaderCell}>{d}</div>
        ))}
      </div>
      <div className={styles.grid}>
        {cells.map((day, i) => {
          if (day == null) {
            return <div key={`b${i}`} className={styles.emptyCell} />;
          }
          const iso = isoDate(year, month, day);
          const info = dayFor(iso);
          const variance = info?.variance ?? 0;
          const even = Math.abs(variance) < 0.005;
          const hasVariance = !even || Boolean(info?.showZero);
          const short = !even && variance < 0;
          const cls = [
            styles.cell,
            info?.hasData ? styles.hasData : "",
            today === iso ? styles.isToday : "",
            info?.locked ? styles.isLocked : "",
            "ds-card--interactive",
          ].filter(Boolean).join(" ");

          const inner = (
            <>
              <div className={styles.cellHeader}>
                <span className={styles.cellDay}>{day}</span>
                {info?.check && (
                  <span
                    className={`${styles.check} ${
                      info.check.ok ? styles.checkOk : styles.checkBad
                    }`}
                    role="img"
                    aria-label={`${info.check.word}: ${info.check.detail}`}
                    title={info.check.detail}
                  >
                    {info.check.ok ? (
                      <svg
                        width="12" height="12" viewBox="0 0 24 24" fill="none"
                        stroke="currentColor" strokeWidth="3.2"
                        strokeLinecap="round" strokeLinejoin="round"
                        aria-hidden="true"
                      >
                        <path d="M5 12.5l4.5 4.5L19 7.5" />
                      </svg>
                    ) : <CrossIcon size={12} strokeWidth={3.2} />}
                    <span className={styles.checkWord} aria-hidden="true">
                      {info.check.word}
                    </span>
                  </span>
                )}
                {info?.locked && (
                  <svg
                    width="12" height="12" viewBox="0 0 24 24"
                    stroke="currentColor" fill="none" strokeWidth="2"
                    strokeLinecap="round" strokeLinejoin="round"
                    className={styles.lockIcon}
                    aria-label={t("calendar.locked")}
                  >
                    <rect x="3" y="11" width="18" height="11" rx="2" ry="2" />
                    <path d="M7 11V7a5 5 0 0 1 10 0v4" />
                  </svg>
                )}
              </div>

              {/* Below 36rem the money is hidden and the day's state
                  shows as dots instead — a phone cell has no room
                  for figures, but "there's an entry, and it was
                  off" still fits. */}
              {info?.hasData && (
                <div className={styles.dots} aria-hidden="true">
                  <span className={`${styles.dot} ${styles.dotEntry}`} />
                  {hasVariance && (
                    <span
                      className={`${styles.dot} ${
                        short ? styles.dotOverNeg : styles.dotOverPos
                      }`}
                    />
                  )}
                  {info.locked && (
                    <span className={`${styles.dot} ${styles.dotLocked}`} />
                  )}
                </div>
              )}

              {info?.primary != null && (
                <div className={styles.moneyWrap}>
                  <div className={styles.money}>{info.primary}</div>
                  {hasVariance && (
                    <span
                      className={`${styles.pill} ${
                        short ? styles.pillShort : styles.pillOver
                      }`}
                      title={info.varianceTitle}
                    >
                      {even ? "" : short ? "−" : "+"}
                      {Math.abs(variance).toLocaleString(undefined, {
                        style: "currency", currency: "USD",
                      })}
                    </span>
                  )}
                  {!hasVariance && info.note && (
                    <span className={`${styles.pill} ${styles.pillNote}`}>{info.note}</span>
                  )}
                </div>
              )}
            </>
          );
          const href = hrefFor(iso);
          const label = ariaLabelFor?.(iso) ?? t("calendar.open", { date: iso });
          // No reachable editor → a plain tile, not a link that bounces.
          return href ? (
            <Link key={iso} to={href} className={cls} aria-label={label}>
              {inner}
            </Link>
          ) : (
            <div
              key={iso}
              className={cls.replace(" ds-card--interactive", "")}
              aria-label={label}
            >
              {inner}
            </div>
          );
        })}
      </div>
    </div>
  );
}
