import { useState, type KeyboardEvent } from "react";

/** The arrow keys, Enter and Escape of the box over the list. `first`:
 *  the row marked before anybody moves (-1 = none). `onKeyDown` says
 *  whether the key was the list's. */
export function useSuggestKeys<T>({ rows, open, close, pick, first = -1 }: {
  rows: T[];
  open: boolean;
  close: () => void;
  pick: (row: T) => void;
  first?: number;
}) {
  // null: nobody moved yet.
  const [marked, setMarked] = useState<number | null>(null);
  const active = Math.min(marked ?? first, rows.length - 1);
  const unmark = () => setMarked(null);
  function onKeyDown(e: KeyboardEvent<HTMLInputElement>): boolean {
    if (!open || rows.length === 0) return false;
    if (e.key === "ArrowDown") setMarked((active + 1) % rows.length);
    else if (e.key === "ArrowUp") {
      setMarked((Math.max(active, 0) - 1 + rows.length) % rows.length);
    } else if (e.key === "Enter" && active >= 0) pick(rows[active]);
    else if (e.key === "Escape") {
      close();
      unmark();
      return true;
    } else return false;
    e.preventDefault();
    return true;
  }
  return { active, mark: setMarked, unmark, onKeyDown };
}
