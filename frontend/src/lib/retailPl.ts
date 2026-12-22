import { monthlyLineName } from "../api/monthly";
import { t, type MessageKey } from "../i18n";

/** The page's own three kinds have no name of the store's. */
const OWN_NAMES: Record<string, MessageKey> = {
  goods: "rpl.kind.goods", fuel: "rpl.kind.fuel", lottery: "rpl.kind.lottery",
};

/** The P&L line a shipped category stands for: its name is ours, so it
 *  is read in the person's language unless the store renamed it. */
function shippedField(slug: string): string {
  if (slug === "bank_charges") return "bank_charges_total";
  return slug.startsWith("pl_") ? slug.slice(3) : "";
}

/** What an amount is for: the store's word, or the page's. */
export function entryKindName(slug: string, name: string): string {
  if (slug in OWN_NAMES) return t(OWN_NAMES[slug]);
  const field = shippedField(slug);
  return field ? monthlyLineName(field, name) : name;
}
