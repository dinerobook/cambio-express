// The arithmetic of an item's cost, price and margin (Price book →
// item page). Dollars in, dollars out, rounded to the cent.

export function cents(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

/** What one costs, from the case after the vendor's discount; null
 *  while the case is not filled in. */
export function costFromCase(
  units: number, caseCost: number, discount: number,
): number | null {
  if (!(units > 0) || !(caseCost > 0)) return null;
  return cents(Math.max(caseCost - discount, 0) / units);
}

/** The part of the price that is profit, in percent; null without a
 *  cost ("100%" on an item with no cost reads as pure profit). */
export function marginOf(price: number, cost: number): number | null {
  if (!(price > 0) || !(cost > 0)) return null;
  return ((price - cost) / price) * 100;
}

/** The price that makes this margin. */
export function priceForMargin(cost: number, margin: number): number | null {
  if (!(cost > 0) || !(margin < 100)) return null;
  return cents(cost / (1 - margin / 100));
}

/** The next price up ending in 9 that reaches the margin goal. */
export function suggestedPrice(cost: number, goal: number): number | null {
  if (!(cost > 0) || !(goal > 0) || !(goal < 100)) return null;
  const exact = (cost / (1 - goal / 100)) * 100;
  return (Math.ceil((exact - 9 - 1e-6) / 10) * 10 + 9) / 100;
}

/** The price to offer after an item's cost went up: the one that keeps
 *  its margin goal, or else the margin it had before. Never less than
 *  it sells for now; null when nothing says what it should earn. */
export function priceAfterCost(item: {
  price: number; cost: number; cost_was: number; margin_goal: number | null;
}): number | null {
  const goal = item.margin_goal ?? marginOf(item.price, item.cost_was) ?? 0;
  const price = suggestedPrice(item.cost, goal);
  return price == null ? null : Math.max(price, item.price);
}
