import type { components } from "../api/openapi";
import { fmtMoney2 } from "../lib/formatters";
import { t, useT } from "../i18n";
import { InfoList, InfoRow, Pill } from "./ui";
import styles from "./ReportDayEntries.module.css";

export type DayEntry = components["schemas"]["DailyLineItemEntry"];

/** The entries a day of a daily-book report adds up (Check deposits,
 *  Daily drops): one line each, time and note on the left, the amount
 *  on the right, so the day reads line by line against the bank
 *  statement (owner, 2026-12-12). The store shows only when the
 *  report covers more than one store. */
export function ReportDayEntries({ entries }: { entries: DayEntry[] }) {
  useT(); // re-render on a language switch
  const manyStores = new Set(entries.map((e) => e.store_id)).size > 1;
  return (
    <InfoList>
      {entries.map((e) => (
        <InfoRow
          key={e.id}
          money
          label={(
            <span className={styles.label}>
              <span className="ds-mono">{e.time ?? t("rep.dayEntries.noTime")}</span>
              {manyStores && <span>{e.store_name}</span>}
              {e.note && <span className="ds-muted">{e.note}</span>}
              {e.from_hold && <Pill tone="info">{t("rep.dayEntries.fromHold")}</Pill>}
            </span>
          )}
          value={fmtMoney2(e.amount)}
        />
      ))}
    </InfoList>
  );
}
