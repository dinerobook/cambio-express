import { useState } from "react";

import type { FilterControls } from "../components/ui/FilterBar";

/** The filters of a short list the browser holds whole (departments,
 *  bank rules, a popup's item picker), in the shape `<FilterBar>` and
 *  `<DataTable>` read. Typing narrows at once: nothing is asked of the
 *  server. A paged list keeps its filters in the URL
 *  (`useUrlFilterState`). */
export function useLocalFilters<K extends string>(
  defaults: Record<K, string>,
): FilterControls<K> {
  const [params, setAll] = useState(defaults);
  const setParams = (patch: Partial<Record<K, string>>) =>
    setAll((cur) => ({ ...cur, ...patch }));
  return {
    params, draft: {}, setParams,
    debounced: (key, value) => setParams({ [key]: value } as Partial<Record<K, string>>),
  };
}
