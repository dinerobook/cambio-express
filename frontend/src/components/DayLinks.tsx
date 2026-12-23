import { t } from "../i18n";
import { formatDate } from "../lib/datetime";
import { fmtNumber } from "../lib/formatters";
import styles from "./DayLinks.module.css";
import { AppLink } from "./ui";

const SHOWN_DAYS = 6;

/** Days as links to their page in a daily book (`to`, which takes
 *  `?date=`); past six, how many more. */
export function DayLinks({ days, to }: { days: string[]; to: string }) {
  return (
    <span className={styles.days}>
      {days.slice(0, SHOWN_DAYS).map((d) => (
        <AppLink key={d} fallback="text" to={`${to}?date=${d}`}>{formatDate(d)}</AppLink>
      ))}
      {days.length > SHOWN_DAYS && (
        <span className="ds-muted">
          {t("rpl.know.moreDays", { count: fmtNumber(days.length - SHOWN_DAYS) })}
        </span>
      )}
    </span>
  );
}
