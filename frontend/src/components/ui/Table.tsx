import type { CSSProperties, ReactNode } from "react";

import { fontSize, space } from "./tokens";
import styles from "./Table.module.css";

// `thStyle` + `tdStyle` are imported from ./tokens.ts directly by
// route callers (re-exported from the ./index.tsx barrel).

/** Auto-styled ``<table>`` with DS th/td defaults. Children pattern
 *  is the standard ``<thead>…<tbody>…``; this just sets borders +
 *  fonts uniformly.
 *
 *  It always fills its box: the table is 100% of the card and a
 *  table too wide for a phone scrolls sideways inside the kit's
 *  `.ds-table-scroll` wrapper, never past the card. A hand-built
 *  `<table>` (a print sheet, a form grid) sits in a
 *  `<div className="ds-table-scroll">` for the same reason —
 *  UI-STANDARDS §7, guarded by consistencyGuards.test.ts.
 *
 *  The wrapper applies a `tbody tr:hover` rule so rows respond
 *  visibly when the cursor passes over them — same vocabulary as
 *  the sidebar's hover rows (background tint only, no transform). */
export function Table({
  children, style,
}: {
  children: ReactNode;
  style?: CSSProperties;
}) {
  return (
    <div className={`ds-table-scroll ${styles.wrap}`}>
      <table
        style={{
          width: "100%",
          borderCollapse: "collapse",
          fontSize: fontSize.base,
          ...style,
        }}
      >
        {children}
      </table>
    </div>
  );
}


/** Loading placeholder for a ``<Table>``. Renders ``rows`` skeleton
 *  rows with ``cols`` shimmer cells each. */
export function TableSkeleton({
  rows = 5, cols = 4,
}: { rows?: number; cols?: number }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: space.sm }}>
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={i}
          style={{ display: "grid", gridTemplateColumns: `repeat(${cols}, 1fr)`, gap: space.md }}
        >
          {Array.from({ length: cols }).map((__, j) => (
            <div key={j} className="ds-skel" style={{ height: "1.2rem" }} />
          ))}
        </div>
      ))}
    </div>
  );
}
