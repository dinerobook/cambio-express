import { useState, type PointerEvent } from "react";

import { useDrawnShares, useSeen } from "../lib/chartMotion";
import { fmtMoney } from "../lib/formatters";
import styles from "./RingChart.module.css";

/** One slice. `series` is its colour, `--db-ring-N`; 0 is the grey of
 *  "Other". The colour belongs to the thing, not to its rank, so a
 *  slice keeps it when the period changes. */
export interface RingPart {
  label: string;
  value: number;
  series: 0 | 1 | 2 | 3 | 4 | 5;
}

const CX = 116, CY = 80, OUT = 98, IN = 64, TILT = 0.7, DEPTH = 15;
// The gap between two slices, in turns.
const GAP = 0.003;

const at = (turn: number, r: number, drop: number) => {
  const a = turn * 2 * Math.PI - Math.PI / 2;
  return `${(CX + r * Math.cos(a)).toFixed(2)} ${(CY + drop + r * TILT * Math.sin(a)).toFixed(2)}`;
};

/** A slice from `from` to `to` (in turns), `drop` below the top face. */
function slice(from: number, to: number, drop: number): string {
  if (to - from > 0.9999) {
    // One part is the whole ring: two ellipses, no seam.
    const ring = (r: number) =>
      `M${at(0, r, drop)} A${r} ${r * TILT} 0 1 1 ${at(0.5, r, drop)} A${r} ${r * TILT} 0 1 1 ${at(0, r, drop)} Z`;
    return `${ring(OUT)} ${ring(IN)}`;
  }
  const big = to - from > 0.5 ? 1 : 0;
  // A thin slice gives up part of its gap, never turns inside out.
  const gap = (r: number) => Math.min((GAP * OUT) / r, (to - from) * 0.4);
  const o = gap(OUT), i = gap(IN);
  return `M${at(from + o, OUT, drop)} A${OUT} ${OUT * TILT} 0 ${big} 1 ${at(to - o, OUT, drop)}`
    + ` L${at(to - i, IN, drop)} A${IN} ${IN * TILT} 0 ${big} 0 ${at(from + i, IN, drop)} Z`;
}

/** What a total is made of, as a raised ring with its total in the
 *  middle and every part written out under it (owner, 2027-01-01:
 *  "just 3d is fine"). The tilt makes the front slices look bigger, so
 *  the list with the amounts and shares is part of the chart, never
 *  left out. At most five parts and "Other". */
export function RingChart({ parts, label, caption }: {
  parts: RingPart[];
  /** What the chart shows, for a screen reader. */
  label: string;
  /** Over the total ("Last 30 days"). */
  caption: string;
}) {
  const [over, setOver] = useState<string | null>(null);
  const total = parts.reduce((sum, p) => sum + p.value, 0);
  const [box, seen] = useSeen<HTMLDivElement>();
  const shares = useDrawnShares(
    Object.fromEntries(parts.map((p) => [`${p.series}:${p.label}`, p.value / total])), seen,
  );
  // In the order of the colours, "Other" last, so a part that leaves
  // when the period changes closes up where it was.
  const arcs = Object.entries(shares)
    .map(([key, share]) => ({ series: Number(key[0]), label: key.slice(2), share }))
    .filter((a) => a.share > 0)
    .sort((a, b) => (a.series || 9) - (b.series || 9))
    .reduce<{ series: number; label: string; from: number; to: number }[]>((done, a) => {
      const from = done.at(-1)?.to ?? 0;
      return [...done, { ...a, from, to: from + a.share }];
    }, []);
  const lit = parts.find((p) => p.label === over);
  const hover = (p: { label: string }) => ({
    onPointerEnter: (e: PointerEvent) => { if (e.pointerType === "mouse") setOver(p.label); },
    onPointerLeave: () => setOver(null),
  });
  return (
    <div className={styles.chart}>
      <div ref={box} className={styles.ring}>
        <svg viewBox="0 0 232 174" role="img" aria-label={label}>
          <g className={styles.sides}>
            {Array.from({ length: DEPTH }, (_, n) => DEPTH - n).map((drop) => arcs.map((a) => (
              <path key={`${a.label}-${drop}`} d={slice(a.from, a.to, drop)} data-series={a.series} />
            )))}
          </g>
          {arcs.map((a) => (
            <path
              key={a.label} d={slice(a.from, a.to, 0)} data-series={a.series}
              className={styles.face} data-dim={(lit && lit.label !== a.label) || undefined}
              {...hover(a)}
            />
          ))}
        </svg>
        <div className={styles.middle} aria-hidden="true">
          <span>{lit?.label ?? caption}</span>
          <strong>{fmtMoney(lit?.value ?? total)}</strong>
        </div>
      </div>
      <ul className={styles.legend}>
        {parts.map((p) => (
          <li key={p.label} data-lit={lit?.label === p.label || undefined} {...hover(p)}>
            <span className={styles.dot} data-series={p.series} aria-hidden="true" />
            <span className={styles.name}>{p.label}</span>
            <span className="ds-mono">{fmtMoney(p.value)}</span>
            <span className={styles.share}>
              {p.value / total < 0.01 ? "<1%" : `${Math.round((p.value / total) * 100)}%`}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
