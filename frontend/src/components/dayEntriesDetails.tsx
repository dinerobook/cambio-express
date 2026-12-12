import type { AggregatedRow } from "../api/reportDrilldown";
import { formatDateCompact } from "../lib/datetime";
import { t } from "../i18n";
import { ReportDayEntries, type DayEntry } from "./ReportDayEntries";
import type { ReportRowDetails } from "./ReportDrilldown";

/** A day row of Check deposits / Daily drops opens to its entries
 *  (the server sends them on each day as `entries`). */
export const dayEntriesDetails: ReportRowDetails<AggregatedRow> = {
  key: (r) => String(r.date),
  label: (r) => t("rep.dayEntries.open", { date: formatDateCompact(String(r.date)) }),
  render: (r) => (
    <ReportDayEntries entries={(r as unknown as { entries?: DayEntry[] }).entries ?? []} />
  ),
};
