import { monthlyLineName } from "../api/monthly";
import type { RetailPLLine } from "../api/retailPl";
import { en } from "../i18n/en";
import { t, type MessageKey } from "../i18n";
import { expenseName } from "./expenses";

/** A source's own line has no name of the store's. */
const OWN_LINES: Record<string, MessageKey> = {
  invoices: "rpl.line.invoices",
  store_use: "rpl.line.storeUse",
  lottery_estimate: "exp.kind.lottery",
  commission_estimate: "rpl.line.commission",
  fuel_card_fees: "rpl.line.fuelCardFees",
};

/** A line's name: ours in the person's language, the store's as it was
 *  typed. A Monthly P&L line is here only as money that is not counted
 *  (its money services are switched off). */
export function lineName(key: string, name: string): string {
  if (Object.hasOwn(OWN_LINES, key)) return t(OWN_LINES[key]);
  if (`sb.${key}` in en) return t(`sb.${key}` as MessageKey);
  if (key.startsWith("pl_")) return monthlyLineName(key.slice(3), name);
  return expenseName(key, name);
}

/** The lines of one part, each name once: "Rent" of the Daily book, of
 *  the Expenses tab and of the bank is one Rent to the store (owner,
 *  2026-12-30). A group stands where its first line stood. */
export function byName(
  lines: RetailPLLine[],
): { name: string; cents: number; lines: RetailPLLine[] }[] {
  const groups = new Map<string, { name: string; cents: number; lines: RetailPLLine[] }>();
  for (const line of lines) {
    const name = lineName(line.key, line.name);
    const same = name.trim().replace(/\s+/g, " ").toLowerCase();
    const group = groups.get(same) ?? { name, cents: 0, lines: [] };
    group.cents += line.amount_cents;
    group.lines.push(line);
    groups.set(same, group);
  }
  return [...groups.values()];
}
