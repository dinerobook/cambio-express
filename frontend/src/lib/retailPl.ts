import { t, type MessageKey } from "../i18n";

/** The page's own three kinds have no name of the store's. */
const OWN_NAMES: Record<string, MessageKey> = {
  goods: "rpl.kind.goods", fuel: "rpl.kind.fuel", lottery: "rpl.kind.lottery",
};

/** What an amount is for: the store's word, or the page's. */
export function entryKindName(slug: string, name: string): string {
  return slug in OWN_NAMES ? t(OWN_NAMES[slug]) : name;
}
