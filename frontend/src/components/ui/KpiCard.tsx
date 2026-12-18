import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { canAccess } from "../../lib/access";
import { fontSize, space, tokens } from "./tokens";

export type KpiTone =
  | "neutral" | "positive" | "negative" | "warning" | "primary" | "neon" | "muted";

const kpiAccent: Record<KpiTone, string> = {
  neutral:  tokens.border,
  primary:  tokens.info,
  neon:     tokens.accent,
  positive: tokens.accent,
  warning:  tokens.warning,
  negative: tokens.negative,
  muted:    tokens.border,
};

/** The value's colour when `colorValue` is set. Neutral tones keep
 *  the body text colour — a grey figure would read as disabled. */
const kpiValueColor: Record<KpiTone, string> = {
  neutral:  tokens.text,
  primary:  tokens.info,
  neon:     tokens.accent,
  positive: tokens.accent,
  warning:  tokens.warning,
  negative: tokens.negative,
  muted:    tokens.text,
};

/** Single stat tile: label / value / sub. Top border accents by
 *  tone. Use mono on the value via the `.ds-kpi-value` class.
 *
 *  `colorValue` also paints the figure in the tone's colour — for a
 *  tile whose number IS the signal (net profit below zero, pending
 *  hours waiting on approval), not for every tile in a row.
 *
 *  The root carries `.ds-kpi-card` so a page with a print sheet can
 *  reset the tile for paper (inline styles otherwise win).
 *
 *  `to`: the tile opens the list of what it counts (UI-STANDARDS §7
 *  "A count opens its list"): the whole tile is the link, for whoever
 *  may open that page; anyone else gets the plain tile. */
export function KpiCard({
  label, value, sub, tone = "neutral", colorValue = false, to,
}: {
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  tone?: KpiTone;
  colorValue?: boolean;
  /** In-app path of the list this tile counts. */
  to?: string;
}) {
  const tile = (
    <div
      className={to ? "ds-kpi-card ds-kpi-card--link" : "ds-kpi-card"}
      style={{
        // A grid / flex child: never wider than its track, so a long
        // value or pill wraps inside the tile instead of pushing out.
        minWidth: 0,
        overflowWrap: "anywhere",
        background: tokens.surface2,
        border: `1px solid ${tokens.border}`,
        borderTop: `3px solid ${kpiAccent[tone]}`,
        borderRadius: "0.75rem",
        padding: `${space.md} ${space.lg}`,
      }}
    >
      <div
        style={{
          fontSize: fontSize.xs,
          textTransform: "uppercase",
          letterSpacing: "0.05em",
          color: tokens.textMuted,
        }}
      >
        {label}
      </div>
      <div
        className="ds-kpi-value"
        style={{
          fontFamily: tokens.fontMono,
          fontSize: fontSize.xl,
          fontWeight: 700,
          marginTop: space.sm,
          color: colorValue ? kpiValueColor[tone] : undefined,
        }}
      >
        {value}
      </div>
      {sub && (
        <div
          style={{
            fontSize: fontSize.sm,
            color: tokens.textMuted,
            marginTop: space.xs,
          }}
        >
          {sub}
        </div>
      )}
    </div>
  );
  if (!to || !canAccess(to)) return tile;
  return <Link to={to} className="ds-kpi-link">{tile}</Link>;
}


/** Auto-fit grid of ``<KpiCard>``s. */
export function KpiGrid({
  children, minWidth = "200px",
}: {
  children: ReactNode;
  /** Minimum tile width before wrapping. 200px default; smaller
   *  for dense tables of metrics. */
  minWidth?: string;
}) {
  return (
    <div
      className="ds-fade-in"
      style={{
        display: "grid",
        gridTemplateColumns: `repeat(auto-fit, minmax(min(${minWidth}, 100%), 1fr))`,
        gap: space.md,
      }}
    >
      {children}
    </div>
  );
}
