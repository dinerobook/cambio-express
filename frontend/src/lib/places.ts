import { useSyncExternalStore } from "react";

import { getCurrentIdentity } from "./auth";

// Where the person has been, so going back lands where they left:
// the same search, filters, sort and page, on the row they opened
// (owner, 2026-12-30; UI-STANDARDS §7b "Going back"). A list keeps
// its state in its URL, so a place is a page and its query; the
// places are the way here, oldest first, the open page last.
// <PlacesHost> writes them on every navigation; <PageCrumbs> reads
// them for its Back button and its links, and a form's Cancel with
// `leftAt`. Kept per login, store and browser tab.

export interface Place {
  path: string;
  /** The query, with its "?". */
  search: string;
  /** The page's own name, for "Back to …". */
  label?: string;
  /** The row opened from this page's list. */
  row?: string;
}

/** Said by a link that is not "one step further" (`Link state`): a
 *  sidebar link starts a new way; a page's tab, and a link up the
 *  trail, take the open page's place. */
export const START_HERE = { move: "start" } as const;
export const SAME_PAGE = { move: "tab" } as const;
export type PlaceMove = "start" | "tab" | "step" | "replace";

const MAX = 20;
const NONE: Place[] = [];
// What was last read, so a reader gets the same list until it changes.
let cache: { raw: string; places: Place[] } = { raw: "", places: NONE };
const listeners = new Set<() => void>();

function storageKey(): string {
  const who = getCurrentIdentity();
  return `db-places:${who?.user_id ?? 0}:${who?.store_id ?? 0}`;
}

function read(): Place[] {
  let raw = "";
  try {
    raw = window.sessionStorage.getItem(storageKey()) ?? "";
  } catch { /* no storage: Back leads to the page above */ }
  if (raw === cache.raw) return cache.places;
  let places = NONE;
  try {
    const saved: unknown = JSON.parse(raw);
    if (Array.isArray(saved)) places = saved as Place[];
  } catch { /* not ours to read */ }
  cache = { raw, places };
  return places;
}

function write(places: Place[]) {
  try {
    window.sessionStorage.setItem(storageKey(), JSON.stringify(places.slice(-MAX)));
  } catch { /* no storage: Back leads to the page above */ }
  listeners.forEach((tell) => tell());
}

/** The app was opened on this page: an address typed, a bookmark, a
 *  reload. Only a reload goes on from where it was. */
export function opened(path: string, search: string) {
  visit(path, search, read().at(-1)?.path === path ? "step" : "start");
}

/** The page changed. A page already on the way here is gone back to
 *  (what came after it is dropped); a new one is one step further. */
export function visit(path: string, search: string, move: PlaceMove) {
  const places = read();
  const at = places.findIndex((p) => p.path === path);
  if (move === "start") return write([{ path, search }]);
  if (at >= 0) {
    return write([...places.slice(0, at), { ...places[at], search }]);
  }
  const last = places.at(-1);
  // Not places to go back to: a form that made something, and a record
  // left for the page above it (`/transfers/2` for `/transfers`).
  const gone = move !== "step" || last?.path.endsWith("/new")
    || last?.path.startsWith(`${path}/`);
  write([...(gone ? places.slice(0, -1) : places), { path, search }]);
}

/** The open page says its name. */
export function nameHere(path: string, label: string) {
  const here = read().at(-1);
  if (here?.path === path && here.label !== label) {
    write([...read().slice(0, -1), { ...here, label }]);
  }
}

/** A row of the open page's list was opened. */
export function rowOpened(row: string) {
  const here = read().at(-1);
  if (here) write([...read().slice(0, -1), { ...here, row }]);
}

/** The row last opened from the open page's list, once. */
export function takeOpenedRow(among: (row: string) => boolean): string | null {
  const here = read().at(-1);
  if (here?.row == null || !among(here.row)) return null;
  const { row, ...rest } = here;
  write([...read().slice(0, -1), rest]);
  return row;
}

/** `to` as the person left it (its search, filters, sort and page)
 *  when it is on the way here, else `to`. For a link or a `navigate`
 *  that goes BACK to a list: a form's Cancel, a record deleted. */
export function leftAt(to: string, places: Place[] = read()): string {
  const [path, query = ""] = to.split("?");
  const place = places.find((p) => p.path === path);
  if (!place) return to;
  const had = new URLSearchParams(place.search);
  // A link to one tab of a page only goes back to that tab.
  const same = [...new URLSearchParams(query)].every(([k, v]) => had.get(k) === v);
  return same ? path + place.search : to;
}

/** The page the person came here from, as they left it, else
 *  `otherwise` (the page was opened by its address). */
export function cameFrom(otherwise: string): string {
  const before = read().at(-2);
  return before ? before.path + before.search : otherwise;
}

function subscribe(tell: () => void) {
  listeners.add(tell);
  return () => { listeners.delete(tell); };
}

/** The way here, the open page last. */
export function usePlaces(): Place[] {
  return useSyncExternalStore(subscribe, read);
}
