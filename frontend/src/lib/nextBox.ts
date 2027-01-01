import { flushSync } from "react-dom";

type Box = HTMLInputElement | HTMLSelectElement;

/** Enter in a form of many boxes goes on to the next one, its text
 *  marked; it never saves a half-typed form. `boxes`: which ones it
 *  stops at, a switched-off one never. False when `from` is the last. */
export function goToNextBox(within: Element, from: Element, boxes = "input, select"): boolean {
  const next = [...within.querySelectorAll<Box>(boxes)].find((one) => !one.disabled
    && from.compareDocumentPosition(one) & Node.DOCUMENT_POSITION_FOLLOWING);
  if (!next) return false;
  // Marked once the box shows its plain number ("20.40" is "20.4"
  // there): a browser lets go of the mark when the text changes.
  flushSync(() => next.focus());
  if (next instanceof HTMLInputElement) next.select();
  return true;
}
