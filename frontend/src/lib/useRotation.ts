import { useEffect, useState } from "react";

const matches = (query: string) =>
  typeof window !== "undefined"
  && typeof window.matchMedia === "function"
  && window.matchMedia(query).matches;

/** One of `count` things in view at a time, moving on by itself.
 *
 *  It waits while the pointer or keyboard focus is inside (`hold`
 *  goes on the element around it), stops for good once the visitor
 *  picks one, and never moves for someone who asked for reduced
 *  motion. `minWidth`: only on a screen at least that wide, for
 *  things whose height changes when they stack on a phone (a page
 *  must not shift under someone reading further down). */
export function useRotation(
  count: number, intervalMs: number, { minWidth = 0 }: { minWidth?: number } = {},
) {
  const [index, setIndex] = useState(0);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [autoplay, setAutoplay] = useState(() =>
    matches(`(min-width: ${minWidth}px)`) && !matches("(prefers-reduced-motion: reduce)"));
  const moving = autoplay && !hovered && !focused;

  useEffect(() => {
    if (!moving) return;
    const id = window.setInterval(() => setIndex((i) => (i + 1) % count), intervalMs);
    return () => window.clearInterval(id);
  }, [moving, count, intervalMs]);

  return {
    index,
    moving,
    pick: (i: number) => { setIndex(i); setAutoplay(false); },
    hold: {
      onMouseEnter: () => setHovered(true),
      onMouseLeave: () => setHovered(false),
      onFocus: () => setFocused(true),
      onBlur: () => setFocused(false),
    },
  };
}
