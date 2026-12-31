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
 *   - Debounce is built in: a tab, a sort or a link pressed while the
 *     typing still waits takes it along, and a page left forgets it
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
 *     <Input
 *       value={filters.draft.q ?? filters.params.q}
 *       onChange={(e) => filters.debounced("q", e.target.value)}
 *     />
 *
 *     <Select
 *       value={filters.params.status}
 *       onChange={(e) => filters.setParam("status", e.target.value)}
 *     />
 *
 *     <Pager page={filters.page} totalPages={apiQuery.data?.total_pages ?? 1}
 *            onPageChange={filters.setPage} />
 */
import { useEffect, useRef, useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";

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
  /** Local draft mirror for debounced inputs: what stands in the box,
   *  also one letter that searches nothing yet. `undefined` for keys
   *  nobody typed in since the URL was changed from outside. */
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
  // What was typed and still waits for its 300 ms. Whatever is pressed
  // first (a tab, a sort, a link) takes it along; nothing is lost, and
  // nothing pressed is undone when the wait is over.
  const waiting = useRef<Partial<Record<TKeys, string>>>({});
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const live = useRef(sp);
  const ours = useRef<string | null>(null);
  // The address of what is on the screen now (see `settle`).
  const location = useLocation();
  const shown = useRef("");
  useEffect(() => { shown.current = window.location.href; }, [location]);

  useEffect(() => {
    live.current = sp;
    // Browser back, a link: the boxes say what the address says. An
    // address written here leaves them as typed: one letter alone is in
    // no address, and was gone from the box of whoever types slowly.
    if (sp.toString() !== ours.current) setDraft({ ...waiting.current });
  }, [sp]);

  // The page was left: what was typed on it is not for the next one.
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  /** The one way into the address. */
  function write(change: (next: URLSearchParams) => void) {
    if (timer.current) clearTimeout(timer.current);
    const next = new URLSearchParams(live.current);
    const typed = Object.entries(waiting.current) as [TKeys, string][];
    // Only a search that is different is a new list, from its first
    // page. One letter searches nothing: the page stays, Next goes on.
    let searched = false;
    for (const [key, value] of typed) {
      const was = next.get(key);
      put(next, key, value.length >= minLength ? value : "");
      if (next.get(key) !== was) searched = true;
    }
    change(next);
    if (searched) next.delete("page");
    waiting.current = {};
    ours.current = next.toString();
    live.current = next;
    setSP(next, { replace: true });
  }

  function setParams(patch: Partial<Record<TKeys, string>>) {
    const without = (d: Partial<Record<TKeys, string>>) => Object.fromEntries(
      Object.entries(d).filter(([key]) => !(key in patch)),
    ) as Partial<Record<TKeys, string>>;
    waiting.current = without(waiting.current);
    setDraft(without);
    write((next) => {
      for (const [key, value] of Object.entries(patch) as [TKeys, string | undefined][]) {
        put(next, key, value);
      }
      if (!("page" in patch)) next.delete("page");
    });
  }

  function setParam(key: TKeys, value: string) {
    setParams({ [key]: value } as Partial<Record<TKeys, string>>);
  }

  function debounced(key: TKeys, value: string) {
    setDraft((d) => ({ ...d, [key]: value }));
    waiting.current = { ...waiting.current, [key]: value };
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(settle, debounceMs);
  }

  /** The typing is over. When a link was pressed whose page is still on
   *  its way, the address is that page's already: wait for it. A page
   *  that was left never comes back here, its timer is gone. */
  function settle() {
    if (window.location.href === shown.current) write(() => {});
    else timer.current = setTimeout(settle, debounceMs);
  }

  function setPage(next: number) {
    write((np) => np.set("page", String(next)));
  }

  function reset() {
    waiting.current = {};
    setDraft({});
    write((np) => { for (const key of [...np.keys()]) np.delete(key); });
  }

  function setPerPage(next: number) {
    setPerPageState(next);
    if (pageSizeKey) writePageSize(pageSizeKey, next);
    write((np) => np.delete("page"));
  }

  const urlDir = sp.get("dir");
  const sort = defaultSort && {
    key: sp.get("sort") || defaultSort.key,
    direction: (urlDir === "asc" || urlDir === "desc"
      ? urlDir : defaultSort.direction) as SortDirection,
    onSort: (key: string, direction: SortDirection) => write((np) => {
      np.set("sort", key);
      np.set("dir", direction);
      np.delete("page");
    }),
  };

  return {
    params, draft, page, setParam, setParams, debounced, setPage, reset,
    perPage, setPerPage, sort,
  };
}

function put(next: URLSearchParams, key: string, value: string | undefined) {
  if (value) next.set(key, value);
  else next.delete(key);
}
