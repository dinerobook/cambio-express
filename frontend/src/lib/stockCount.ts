import type { CountedItem } from "../api/catalog";

// Counting an item: a person counts what stands on the shelf, cases,
// cartons and loose ones apart, and the app adds them up in singles.

export interface CountBox {
  key: string;
  /** How many singles one of these holds. */
  units: number;
  /** The carton's own name; "" for a case or a loose one. */
  name: string;
}

/** What was typed, by box. */
export type Counts = Readonly<Record<string, string>>;

export const CASE = "case";
export const ONE = "one";
export const packKey = (itemId: number) => `pack-${itemId}`;

/** The boxes an item is counted in, the largest first. */
export function countBoxes(item: CountedItem): CountBox[] {
  const boxes: CountBox[] = item.packs.map((pack) => ({
    key: packKey(pack.item_id), units: pack.units, name: pack.name,
  }));
  if ((item.case_size ?? 0) > 1) {
    boxes.push({ key: CASE, units: item.case_size ?? 1, name: "" });
  }
  boxes.sort((a, b) => b.units - a.units);
  return [...boxes, { key: ONE, units: 1, name: "" }];
}

/** More digits than this is a barcode scanned into the box. */
const MAX_DIGITS = 6;

export const isScanCode = (typed: string) =>
  typed.replace(/\D/g, "").length > MAX_DIGITS;

/** Everything together, in singles; null while nothing (or a barcode)
 *  is typed. An empty box beside a typed one is none of those. */
export function countTotal(item: CountedItem, counts: Counts): number | null {
  const boxes = countBoxes(item);
  const typed = boxes.filter(({ key }) => counts[key]?.trim());
  if (typed.length === 0 || typed.some(({ key }) => isScanCode(counts[key]))) {
    return null;
  }
  return typed.reduce(
    (sum, { key, units }) => sum + units * Number(counts[key]), 0,
  );
}
