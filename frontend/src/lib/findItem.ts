import type { PriceBookItem, ScanLookup } from "../api/catalog";
import type { AlertTone } from "../components/ui";

// What is typed into the box that finds an item (components/FindItem.tsx).

/** Letters: a name, not a UPC. */
export const isName = (text: string) => /\p{L}/u.test(text);

/** A UPC with letters in it, not a name ("AB12345"). */
export const looksLikeCode = (text: string) =>
  !/\s/.test(text) && text.replace(/\D/g, "").length >= 4;

/** What was typed is the vendor's own number for the item, whichever way
 *  its letters and zeros in front are written. */
export function isVendorNumber(item: PriceBookItem, text: string): boolean {
  const bare = (s: string) => s.trim().replace(/^0+/, "").toLowerCase();
  return bare(text) !== "" && bare(item.item_number) === bare(text);
}

/** What a new item starts with: its name as typed, or what its UPC is. */
export interface NewItemStart { name?: string; scan?: ScanLookup }

/** What the last find said; `start`: it can be added as a new item,
 *  `item`: it is this one, and its page can be opened. */
export interface FindNotice {
  tone: AlertTone;
  text: string;
  start?: NewItemStart;
  item?: PriceBookItem;
}
