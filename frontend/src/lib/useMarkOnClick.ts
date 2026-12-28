import { useMemo, useRef, type MouseEvent } from "react";

/** The first click into a number box marks what it holds, as Tab does:
 *  30 typed on "20.40" is 30, not 20.430. The next click puts the cursor
 *  where it went, to change one digit. Goes on the element around the
 *  boxes; a box of words is left alone. For a page whose work is typing
 *  new figures over old ones (a purchase invoice's costs). */
export function useMarkOnClick() {
  const entered = useRef<EventTarget | null>(null);
  return useMemo(() => ({
    onMouseDown: (e: MouseEvent) => {
      entered.current = e.target === document.activeElement ? null : e.target;
    },
    onClick: (e: MouseEvent) => {
      const box = e.target;
      if (box !== entered.current || !(box instanceof HTMLInputElement)) return;
      // What was marked by dragging is the person's own choice.
      if (
        box.getAttribute("inputmode") === "decimal"
        && box.selectionStart === box.selectionEnd
      ) box.select();
    },
  }), []);
}
