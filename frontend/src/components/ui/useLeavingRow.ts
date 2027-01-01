import { useEffect, useRef, useState } from "react";

/** As long as `.leaves` in DataTable.module.css. */
const LEAVE_MS = 150;

type Key = string | number;
interface Shown<T> { row: T; key: Key; index: number; leaves: boolean; closes: boolean }
interface State<T> {
  rows: T[]; keys: Key[];
  /** The search and sort the rows were drawn under. */
  view: string;
  /** The row on its way out, still drawn at its old place. */
  gone: { row: T; key: Key; at: number } | null;
  /** From which row on the list moves up, and by how much. */
  closing: { at: number; gap: number } | null;
}

/** jsdom, and a person who asked for no movement, get none. */
export const moves = () => typeof Element.prototype.getAnimations === "function"
  && !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** Which row went: exactly one is missing, the others are where they
 *  were (the next page may have lent one at the end). A new page, sort
 *  or search is another list, and does not move. */
export function goneAt(before: readonly Key[], now: readonly Key[]): number {
  if (now.length === 0) return -1;
  const at = before.findIndex((k, i) => k !== now[i]);
  if (at < 0) return -1;
  const rest = before.filter((_, i) => i !== at);
  const extra = now.length - rest.length;
  const same = rest.every((k, i) => k === now[i]) && !now.includes(before[at]);
  return same && (extra === 0 || extra === 1) ? at : -1;
}

/** The rows of a list, where a row that was deleted slides out before
 *  the ones below close the gap. Nobody waits for it: the row is already
 *  gone for the keyboard and a screen reader. */
export function useLeavingRow<T>(
  rows: T[], rowKey: (row: T, index: number) => Key,
  /** The search and sort the table does by itself: when they change,
   *  a row that is not there any more was not deleted. */
  view = "",
): { shown: Shown<T>[]; gap: number; leavingRow: React.RefObject<HTMLTableRowElement | null> } {
  const leavingRow = useRef<HTMLTableRowElement>(null);
  const keys = rows.map(rowKey);
  const [state, setState] = useState<State<T>>({ rows, keys, view, gone: null, closing: null });
  let cur = state;
  if (state.rows !== rows) {
    cur = { ...state, rows, keys, view };
    if (keys.join("\n") !== state.keys.join("\n")) {
      // A key made from the place in the list does not say which row went.
      const at = rowKey.length > 1 || state.view !== view || !moves() ? -1 : goneAt(state.keys, keys);
      cur.gone = at < 0 ? null : { row: state.rows[at], key: state.keys[at], at };
      cur.closing = null;
    }
    setState(cur);
  }
  const { gone, closing } = cur;
  useEffect(() => {
    if (!gone) return;
    const timer = window.setTimeout(() => {
      const gap = leavingRow.current?.offsetHeight ?? 0;
      setState((s) => (s.gone === gone ? { ...s, gone: null, closing: { at: gone.at, gap } } : s));
    }, LEAVE_MS);
    return () => window.clearTimeout(timer);
  }, [gone]);

  const shown = rows.map((row, index): Shown<T> => ({
    row, key: keys[index], index, leaves: false, closes: closing != null && index >= closing.at,
  }));
  if (gone) shown.splice(gone.at, 0, { ...gone, index: gone.at, leaves: true, closes: false });
  return { shown, gap: closing?.gap ?? 0, leavingRow };
}
