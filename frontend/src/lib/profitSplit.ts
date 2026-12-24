/** Hundredths of a percent, whole: "adds up to 100%" is exact. */
export const toBp = (percent: number): number => Math.round(percent * 100);

/** `amount` dollars split by the shares, to the cent. The parts always
 *  add up to the amount: the cents rounding leaves go to the shares it
 *  cut the most, the first of two equal ones. */
export function splitAmount(amount: number, percents: number[]): number[] {
  const cents = Math.round(Math.abs(amount) * 100);
  const exact = percents.map((p) => (cents * toBp(p)) / 10_000);
  const parts = exact.map(Math.floor);
  const whole = percents.reduce((n, p) => n + toBp(p), 0) === 10_000;
  let left = whole ? cents - parts.reduce((n, p) => n + p, 0) : 0;
  const order = exact
    .map((x, i) => ({ i, cut: x - parts[i] }))
    .sort((a, b) => b.cut - a.cut || a.i - b.i);
  for (const { i } of order) {
    if (left <= 0) break;
    parts[i] += 1;
    left -= 1;
  }
  return parts.map((p) => (amount < 0 && p ? -p : p) / 100);
}
