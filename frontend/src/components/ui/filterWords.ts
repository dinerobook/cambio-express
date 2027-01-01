import { formatDate, isIsoDay } from "../../lib/datetime";
import { rangeLabel } from "../../lib/dateRanges";
import { t as translate } from "../../i18n";
import type { FilterBarProps, ListFilter } from "./FilterBar";

/** What a filter that is on says ("Status: Sent"), else null. */
export function chipText(f: ListFilter, params: Record<string, string>): string | null {
  if (f.type === "dates") {
    const [from, to] = [params[f.from], params[f.to]].map((d) => (isIsoDay(d) ? d : ""));
    if (!from && !to) return null;
    const days = from && to ? rangeLabel({ from, to })
      : from ? translate("filter.since", { date: formatDate(from) })
        : translate("filter.until", { date: formatDate(to) });
    return `${f.label}: ${days}`;
  }
  const value = params[f.key];
  if (!value) return null;
  if (f.type === "tick") return f.label;
  const picked = f.options
    .flatMap((o) => ("group" in o ? o.options : [o]))
    .find((o) => o.value === value);
  // The options may still be loading (a store's departments).
  return picked ? `${f.label}: ${picked.label}` : f.label;
}

/** The search or a filter of this list is on: an empty list then says
 *  that nothing matches, not that there is nothing. */
export function isNarrowed<K extends string>(
  { controls, search, filters }: Pick<FilterBarProps<K>, "controls" | "search" | "filters">,
): boolean {
  const params: Record<string, string> | undefined = controls?.params;
  if (!params) return false;
  return Boolean(search != null && params.q?.trim())
    || (filters ?? []).some((f) => chipText(f, params) != null);
}
