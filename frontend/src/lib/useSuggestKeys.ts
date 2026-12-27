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
  const [marked, setMarked] = useState(first);
  const active = Math.min(marked, rows.length - 1);
  function onKeyDown(e: KeyboardEvent<HTMLInputElement>): boolean {
    if (!open || rows.length === 0) return false;
    if (e.key === "ArrowDown") setMarked((active + 1) % rows.length);
    else if (e.key === "ArrowUp") {
      setMarked((Math.max(active, 0) - 1 + rows.length) % rows.length);
    } else if (e.key === "Enter" && active >= 0) pick(rows[active]);
    else if (e.key === "Escape") {
      close();
      setMarked(first);
      return true;
    } else return false;
    e.preventDefault();
    return true;
  }
  return { active, mark: setMarked, unmark: () => setMarked(first), onKeyDown };
}
