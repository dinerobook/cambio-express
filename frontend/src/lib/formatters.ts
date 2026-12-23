// Shared money + number formatting. Single source of truth so
// every table, KPI card, and detail row formats consistently.

/** Format a number as $X,XXX (no decimals). Good for KPI cards
 *  and summary stats where cents don't matter. */
export function fmtMoney(n: number | null | undefined): string {
  if (n == null || !isFinite(n)) return "$0";
  // Sign before the "$": -$50, never $-50.
  const sign = Math.round(n) < 0 ? "-" : "";
  return `${sign}$${Math.abs(n).toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

/** Format a number as $X,XXX.XX (2 decimals). Good for line items,
 *  transfer amounts, fees — anywhere cents matter. */
export function fmtMoney2(n: number | null | undefined): string {
  if (n == null || !isFinite(n)) return "$0.00";
  // Sign before the "$": -$50.50, never $-50.50. A value that rounds
  // to zero cents shows as $0.00, not -$0.00.
  const sign = Math.round(n * 100) < 0 ? "-" : "";
  return `${sign}$${Math.abs(n).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

/** A price in cents as people say it: "$35", "$1,100", and "$99.50"
 *  only when there are cents to show. */
export function wholeMoney(cents: number): string {
  return fmtMoney2(cents / 100).replace(/\.00$/, "");
}

/** Gallons and quantities as the register states them: up to three
 *  decimals (fuel volume is metered to the thousandth), with commas.
 *  The register import page and the fuel book share it. */
export function fmtQuantity(n: number | null | undefined): string {
  if (n == null || !isFinite(n)) return "0";
  return n.toLocaleString(undefined, { maximumFractionDigits: 3 });
}

/** Format a number as a locale-aware integer with commas. */
export function fmtNumber(n: number | null | undefined): string {
  if (n == null || !isFinite(n)) return "0";
  return n.toLocaleString(undefined, { maximumFractionDigits: 0 });
}

/** A count with its noun: "1 transfer", "1,204 transfers". The one
 *  way a page says how many of something there are (list subtitles,
 *  result counts), so the number gets its thousands separator and
 *  the noun agrees with it. `plural` defaults to `singular + "s"`. */
export function fmtCount(
  n: number | null | undefined, singular: string, plural = `${singular}s`,
): string {
  const v = n == null || !isFinite(n) ? 0 : n;
  return `${fmtNumber(v)} ${v === 1 ? singular : plural}`;
}

/** A change since the prior period as "▲ $1,234" / "▼ 12": an arrow
 *  for the direction, then the size — through fmtMoney for money,
 *  fmtNumber for a count. Zero reads as "▲". Empty string when there
 *  is no number to show. Colour it with `<Delta>`. */
export function fmtDelta(
  delta: number | null | undefined,
  kind: "money" | "count" = "count",
): string {
  if (delta == null || !isFinite(delta)) return "";
  const arrow = delta >= 0 ? "▲" : "▼";
  const size = Math.abs(delta);
  return `${arrow} ${kind === "money" ? fmtMoney(size) : fmtNumber(size)}`;
}

/** Hours worked as "7.50" (two decimals, no unit). "—" when there is
 *  no figure yet (an open shift). */
export function fmtHours(h: number | null | undefined): string {
  if (h == null || !isFinite(h)) return "—";
  return h.toFixed(2);
}

// Date and time formatters live in lib/datetime.ts (store
// timezone, UTC parsing of API timestamps).
