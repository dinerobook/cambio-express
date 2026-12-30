import { addDaysIso, daysAgoIso, isIsoDay, todayIso } from "./datetime";

// The date a person types from a paper: an invoice, an expense. A wrong
// year is easily typed and hard to see later: the goods would be in
// stock and in what items cost from that day, not from the paper's, and
// an expense in a month nobody opens.

/** No paper says such a day (the server refuses the same: `paper_day`,
 *  api/Core/Clock.py). */
export const couldBe = (day: string) =>
  isIsoDay(day) && day >= "2000-01-01" && day <= addDaysIso(todayIso(), 366);

/** Older than this is asked about: about half a year. */
export const OLD_AFTER_DAYS = 180;

/** What is unusual about it: asked before it counts, never refused. */
export function dateDoubt(day: string): "ahead" | "old" | null {
  if (day > todayIso()) return "ahead";
  return day < daysAgoIso(OLD_AFTER_DAYS) ? "old" : null;
}
