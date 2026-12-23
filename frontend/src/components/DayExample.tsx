import { useT, type Translate } from "../i18n";
import {
  dayTotals, EXAMPLE_DAYS, SOURCE_LABELS, type ExampleLine,
} from "../lib/exampleDays";
import { fmtMoney2 } from "../lib/formatters";
import { useRotation } from "../lib/useRotation";
import styles from "./DayExample.module.css";
import { TabsBar, TabsButton } from "./ui";

/** How long each store's day stays up before the next one. */
export const DAY_EXAMPLE_INTERVAL_MS = 7000;

/** One closed day, for the kind of store the visitor runs: the same
 *  In | Out sheet the daily books use, each figure saying where it
 *  came from.
 *
 *  It moves on to the next kind of store by itself (`useRotation`),
 *  but not where the columns stack and the days differ in height. */
export function DayExample() {
  const t = useT();
  const { index, moving, pick, hold } = useRotation(
    EXAMPLE_DAYS.length, DAY_EXAMPLE_INTERVAL_MS, { minWidth: 960 },
  );
  const day = EXAMPLE_DAYS[index];
  const { moneyIn, moneyOut, overShort } = dayTotals(day);

  return (
    <section className={styles.example} aria-label={t("site.day.aria")} {...hold}>
      <TabsBar wrap>
        {EXAMPLE_DAYS.map((d, i) => (
          <TabsButton
            key={d.key}
            active={i === index}
            onClick={() => pick(i)}
          >
            {t(d.label)}
          </TabsButton>
        ))}
      </TabsBar>

      <div className={styles.sheet} aria-live={moving ? "off" : "polite"}>
        <p className={styles.note}>{t(day.note)}</p>
        {/* key= remounts the columns on a swap so they fade in. */}
        <div key={day.key} className={styles.columns}>
          <Column title={t("sb.col.sales")} lines={day.moneyIn} total={moneyIn} t={t} />
          <Column title={t("sb.col.tenders")} lines={day.moneyOut} total={moneyOut} t={t} />
        </div>
        <div className={styles.result}>
          <span>
            {overShort === 0
              ? t("site.day.even")
              : overShort > 0 ? t("site.day.over") : t("site.day.short")}
          </span>
          <span
            className={`${styles.resultFigure} ${overShort < 0 ? styles.short : ""}`}
            data-testid="over-short"
          >
            {fmtMoney2(Math.abs(overShort) / 100)}
          </span>
        </div>
      </div>
      <p className={styles.caption}>{t("site.day.caption")}</p>
    </section>
  );
}

function Column({ title, lines, total, t }: {
  title: string; lines: ExampleLine[]; total: number; t: Translate;
}) {
  return (
    <div className={styles.column}>
      <h3 className={styles.columnTitle}>{title}</h3>
      <ul className={styles.lines}>
        {lines.map((line) => (
          <li key={line.label} className={styles.line}>
            <span className={styles.lineName}>
              {t(line.label)}
              <span className={styles.from}>{t(SOURCE_LABELS[line.from])}</span>
            </span>
            <span className={styles.amount}>{fmtMoney2(line.cents / 100)}</span>
          </li>
        ))}
      </ul>
      <div className={styles.total}>
        <span>{t("daily.total")}</span>
        <span className={styles.amount}>{fmtMoney2(total / 100)}</span>
      </div>
    </div>
  );
}
