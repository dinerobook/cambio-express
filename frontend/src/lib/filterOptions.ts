import type { FilterOption } from "../components/ui/FilterBar";

/** Rows with an id and a name (departments, vendors, people) as the
 *  choices of a `<FilterBar>` filter; none while they load. */
export function idOptions(
  rows: readonly { id: number; name: string }[] | undefined,
): FilterOption[] {
  return (rows ?? []).map((r) => ({ value: String(r.id), label: r.name }));
}
