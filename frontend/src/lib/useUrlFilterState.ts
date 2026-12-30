/**
 * useUrlFilterState — list/search page state synced to URL params.
 *
 * Standardises the pattern shared across Transfers, AdminAuditLog,
 * and any future list page:
 *
 *   - `params` reflect the current URL (string values, easy to feed
 *     straight into API hooks)
 *   - `setParam(key, value)` updates the URL + resets `page` to 1
 *     (since changing a filter invalidates the current page)
 *   - `setPage(n)` keeps the rest of the URL intact
 *   - `debounced(key)` lets you wire a debounced search input
 *     without rebuilding the timer dance in every page
 *
 * Why URL state (not React state):
 *   - Refresh + back/forward restore the view
 *   - Shareable links reproduce the exact filter combination
 *   - One source of truth — no draft/applied dual state
 *
 * Why a hook (not raw useSearchParams):
 *   - Filters reset page automatically (this is wrong to forget)
 *   - Debounce is built in with the right race-condition handling
 *   - 2-char minimum on free-text inputs matches CLAUDE.md's
 *     "Table search UX" invariant
 *
 * Typical usage:
 *
 *     const filters = useUrlFilterState({
 *       q: "",
 *       status: "",
 *       date_from: "",
 *       date_to: "",
 *     });
 *
 *     const apiQuery = useThings({
 *       page: filters.page,
 *       q: filters.params.q,
 *       status: filters.params.status,
 *     });
 *
 *     <DataTable controls={filters} search="Name" filters={[…]} … />
 *
 *     <Pager page={filters.page} totalPages={apiQuery.data?.total_pages ?? 1}
 *            onPageChange={filters.setPage} />
 */
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { DEFAULT_PAGE_SIZE, readPageSize, writePageSize } from "./pagination";

interface Options {
  /** Debounce window for `debounced()` updates. Defaults to 300ms. */
  debounceMs?: number;
  /** Minimum input length before a debounced update writes to URL.
   *  Strings shorter than this still clear (length 0). Defaults to 2,
   *  matching the CLAUDE.md table-search-UX invariant. */
  minLength?: number;
  /** Remember this list's rows-per-page choice under this name
   *  (per viewer, in browser storage). Without it ``perPage`` is the
   *  default 50 and ``setPerPage`` only lasts for the visit. */
  pageSizeKey?: string;
  /** Turns on column sorting from the URL's ``sort`` + ``dir``;
   *  this is the order when the URL names none. */
  defaultSort?: SortState;
}

export type SortDirection = "asc" | "desc";

export interface SortState {
  key: string;
  direction: SortDirection;
}

export interface UrlFilterState<TKeys extends string> {
  /** Current URL param values (one per key, empty string when unset). */
  params: Record<TKeys, string>;
  /** Local draft mirror for debounced inputs. `undefined` for keys
   *  that haven't been edited since the URL last changed. */
  draft: Partial<Record<TKeys, string>>;
  /** Current page (1-based). */
  page: number;
  /** Update a single filter immediately. Resets `page` to 1. */
  setParam: (key: TKeys, value: string) => void;
  /** Update several filters at once (a date range's two ends).
   *  Resets `page` to 1. */
  setParams: (patch: Partial<Record<TKeys, string>>) => void;
  /** Update a free-text filter via debounce. Resets `page` to 1
   *  once the debounce fires. Keeps `draft[key]` populated so the
   *  input renders the in-flight value. */
  debounced: (key: TKeys, value: string) => void;
  /** Jump to a specific page. Other filters untouched. */
  setPage: (next: number) => void;
  /** Clear every filter (and reset page). */
  reset: () => void;
  /** Rows per page — one of ``PAGE_SIZES``. */
  perPage: number;
  /** Change rows per page; returns to page 1. */
  setPerPage: (next: number) => void;
  /** Current sort + a setter that writes it to the URL and returns
   *  to page 1 — the shape ``<DataTable sort>`` takes. Undefined
   *  unless ``defaultSort`` was given. */
  sort?: SortState & {
    onSort: (key: string, direction: SortDirection) => void;
  };
}

export function useUrlFilterState<TKeys extends string>(
  defaults: Record<TKeys, string>,
  options: Options = {},
): UrlFilterState<TKeys> {
  const { debounceMs = 300, minLength = 2, pageSizeKey, defaultSort } = options;
  const [perPage, setPerPageState] = useState<number>(
    () => (pageSizeKey ? readPageSize(pageSizeKey) : DEFAULT_PAGE_SIZE),
  );
  const [sp, setSP] = useSearchParams();
  const keys = Object.keys(defaults) as TKeys[];

  const params = keys.reduce((acc, key) => {
    acc[key] = sp.get(key) ?? defaults[key];
    return acc;
  }, {} as Record<TKeys, string>);
  const page = Number(sp.get("page") ?? 1) || 1;

  const [draft, setDraft] = useState<Partial<Record<TKeys, string>>>({});
  const debounceRefs = useRef<Record<string, ReturnType<typeof setTimeout> | null>>({});

  // The URL as it is NOW. A write that waits (the search's debounce)
  // starts from this, not from the URL it was typed on: a filter
  // picked while the search was still waiting used to be undone.
  const latest = useRef(sp);
  useEffect(() => { latest.current = sp; }, [sp]);
  function write(next: URLSearchParams) {
    latest.current = next;
    setSP(next, { replace: true });
  }

  // Leaving the list drops a search that is still waiting: it must
  // not pull the person back from the page they just opened.
  useEffect(() => {
    const timers = debounceRefs.current;
    return () => {
      for (const timer of Object.values(timers)) if (timer) clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- clear local drafts whenever the URL changes externally (browser back, link arrival)
    setDraft({});
  }, [sp]);

  function setParams(patch: Partial<Record<TKeys, string>>) {
    const next = new URLSearchParams(latest.current);
    for (const [key, value] of Object.entries(patch) as [TKeys, string | undefined][]) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    if (!("page" in patch)) next.delete("page");
    write(next);
  }

  function setParam(key: TKeys, value: string) {
    setParams({ [key]: value } as Partial<Record<TKeys, string>>);
  }

  function debounced(key: TKeys, value: string) {
    setDraft((d) => ({ ...d, [key]: value }));
    if (debounceRefs.current[key as string]) {
      clearTimeout(debounceRefs.current[key as string] as ReturnType<typeof setTimeout>);
    }
    debounceRefs.current[key as string] = setTimeout(() => {
      const writeValue = value.length === 0 || value.length >= minLength ? value : "";
      const next = new URLSearchParams(latest.current);
      if (writeValue) next.set(key, writeValue);
      else next.delete(key);
      next.delete("page");
      write(next);
    }, debounceMs);
  }

  function setPage(next: number) {
    const np = new URLSearchParams(latest.current);
    np.set("page", String(next));
    write(np);
  }

  function reset() {
    const np = new URLSearchParams();
    write(np);
    setDraft({});
  }

  function setPerPage(next: number) {
    setPerPageState(next);
    if (pageSizeKey) writePageSize(pageSizeKey, next);
    const np = new URLSearchParams(latest.current);
    np.delete("page");
    write(np);
  }

  const urlDir = sp.get("dir");
  const sort = defaultSort && {
    key: sp.get("sort") || defaultSort.key,
    direction: (urlDir === "asc" || urlDir === "desc"
      ? urlDir : defaultSort.direction) as SortDirection,
    onSort: (key: string, direction: SortDirection) => {
      const np = new URLSearchParams(latest.current);
      np.set("sort", key);
      np.set("dir", direction);
      np.delete("page");
      write(np);
    },
  };

  return {
    params, draft, page, setParam, setParams, debounced, setPage, reset,
    perPage, setPerPage, sort,
  };
}
