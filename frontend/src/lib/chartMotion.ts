import { useEffect, useRef, useState } from "react";

/** How long a chart takes to draw itself, in ms: the kit's
 *  `--ds-dur-draw`, and none for a person who asked for less motion.
 *  Read here because CSS cannot reach inside a canvas or a path. */
export function drawSpeed(): number {
  if (typeof window === "undefined") return 0;
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches) return 0;
  const speed = getComputedStyle(document.documentElement).getPropertyValue("--ds-dur-draw").trim();
  return (parseFloat(speed) || 0) * (speed.endsWith("ms") ? 1 : 1000);
}

/** True from the first time a good part of the element is on the
 *  screen, so a chart further down draws when it is scrolled to and not
 *  before. True at once where nothing will move. */
export function useSeen<T extends Element>() {
  const ref = useRef<T>(null);
  const [seen, setSeen] = useState(() => typeof IntersectionObserver === "undefined" || !drawSpeed());
  useEffect(() => {
    if (seen || !ref.current) return;
    const watch = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) setSeen(true);
    }, { threshold: 0.35 });
    watch.observe(ref.current);
    return () => watch.disconnect();
  }, [seen]);
  return [ref, seen] as const;
}

/** `target` as it is drawn now: each share grows from nothing once
 *  `start` is true, and slides to its new size when it changes. A name
 *  that left slides to nothing. */
export function useDrawnShares(target: Record<string, number>, start: boolean): Record<string, number> {
  const [shown, setShown] = useState<Record<string, number>>({});
  const now = useRef(shown);
  const speed = drawSpeed();
  const key = JSON.stringify(target);
  useEffect(() => {
    if (!start || !speed) return;
    const to = JSON.parse(key) as Record<string, number>;
    const from = now.current;
    const names = [...new Set([...Object.keys(from), ...Object.keys(to)])];
    let frame = 0;
    let began: number | null = null;
    const step = (time: number) => {
      began ??= time;
      const left = (1 - Math.min((time - began) / speed, 1)) ** 3;
      now.current = left === 0 ? to : Object.fromEntries(
        names.map((n) => [n, (to[n] ?? 0) + ((from[n] ?? 0) - (to[n] ?? 0)) * left]),
      );
      setShown(now.current);
      if (left > 0) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [key, start, speed]);
  return speed ? shown : target;
}
