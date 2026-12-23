import { t } from "../i18n";
import { formatDate } from "./datetime";
import { fmtNumber } from "./formatters";

const SAID = 3;

/** Days in a sentence: "Dec 2, 2026, Dec 3, 2026 and 4 more". */
export function dayListText(days: string[]): string {
  const said = days.slice(0, SAID).map((d) => formatDate(d)).join(", ");
  return days.length > SAID
    ? `${said} ${t("rpl.know.moreDays", { count: fmtNumber(days.length - SAID) })}`
    : said;
}
