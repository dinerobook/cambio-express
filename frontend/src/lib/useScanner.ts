import { useEffect, useRef } from "react";

// A scanner is a keyboard that types very fast and then presses
// Enter. It types wherever the cursor happens to be: into the cost that
// was just typed, or "on" a popup's button, which its Enter then
// presses. This hears a scan anywhere on the page, keeps its keys from
// doing anything there and hands the code over.

/** The longest pause between two keys of a scan, in milliseconds. Most
 *  scanners need 10 to 30, and the computer's clock adds up to 16;
 *  nobody types six keys in a row this fast. */
const PAUSE = 70;
/** But one without a wire may stop once or twice in the middle of a
 *  code. Half a UPC is another item, so what came before a stop
 *  this short belongs to it when the two together are a UPC. */
const STOP = 1000;
const MOST_STOPS = 2;
const SHORTEST = 6;
/** A whole UPC has 12 to 14 digits. */
const WHOLE = 12;
const LONGEST = 14;
/** Letters may be part of a code; a word typed fast is none. */
const FEWEST_DIGITS = 4;

type Box = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;

/** Keys that came one right after the other. */
interface Run<Page> {
  text: string;
  /** The boxes it was typed into, as they were before it. */
  before: Map<Box, string>;
  /** What `onStart` said at its first key. */
  page: Page | undefined;
}

/** One key, and what there was before it. */
interface Key<Page> {
  text: string;
  /** The box it went into, and what that said. */
  box: Box | null;
  was: string;
  page: Page | undefined;
}

const boxOf = (el: Element | null): Box | null => (
  el instanceof HTMLInputElement || el instanceof HTMLSelectElement
    || el instanceof HTMLTextAreaElement ? el : null
);

/** Sets a box the way a person would, so its `onChange` runs. */
function putBack(box: Box, text: string) {
  if (box.value === text) return;
  const proto = Object.getPrototypeOf(box) as Box;
  Object.getOwnPropertyDescriptor(proto, "value")?.set?.call(box, text);
  box.dispatchEvent(new Event(
    box instanceof HTMLSelectElement ? "change" : "input", { bubbles: true },
  ));
}

/** A whole UPC (UPC-A, EAN-13, GTIN-14): its last digit is right. */
function isWholeUpc(text: string): boolean {
  return /^\d{12,14}$/.test(text) && [...text.padStart(14, "0")]
    .reduce((sum, digit, i) => sum + Number(digit) * (i % 2 ? 1 : 3), 0) % 10 === 0;
}

/** Scanned into a box that keeps what is scanned into it, so it stays
 *  there: a search, a UPC box ("always"), or any other box that asks for
 *  one (`data-own-scan`) while it is empty. */
const isItsOwn = (run: Run<unknown>) => [...run.before].some(([box, before]) => (
  box.type === "search" || box.dataset.ownScan === "always"
    || (box.dataset.ownScan != null && before === "")
));

/** A popup is open: it asks for something else than the page's box. A
 *  list under a box or a calendar is none. */
export const popupIsOpen = () => (
  document.querySelector("[role=dialog]:not(.ds-popover)") != null);

/** The scan these runs end with. `atOnce`: its Enter came right behind
 *  it, as a scanner's does. `typed`: the last keys, whatever the pauses
 *  between them. */
function scanIn<Page>(
  runs: Run<Page>[], typed: Key<Page>[], atOnce: boolean,
): Run<Page> | null {
  const together = (parts: Run<Page>[]): Run<Page> => ({
    ...parts[0], text: parts.map((run) => run.text).join(""),
    // Each box as it was before the first of them.
    before: new Map([...parts].reverse().flatMap((run) => [...run.before])),
  });
  for (let n = 1; n <= runs.length; n += 1) {
    const whole = together(runs.slice(-n));
    if (isWholeUpc(whole.text)) return isItsOwn(whole) ? null : whole;
  }
  if (!atOnce) return null;
  // A computer too busy to keep up stops longer and oftener than any
  // scanner: the last keys are a UPC all the same.
  for (let n = WHOLE; n <= typed.length; n += 1) {
    const whole = together(typed.slice(-n).map(({ text, box, was, page }) => ({
      text, page, before: new Map(box ? [[box, was]] : []),
    })));
    if (isWholeUpc(whole.text)) return isItsOwn(whole) ? null : whole;
  }
  // Any other code has nothing to check it by. In the scan box, a stop
  // in the middle of one shows: the box holds these runs and no more.
  const all = together(runs);
  const box = boxOf(document.activeElement);
  const last = box?.dataset.scanBox != null && box.value === all.text
    ? all : runs[runs.length - 1];
  return last.text.length >= SHORTEST
    && last.text.replace(/\D/g, "").length >= FEWEST_DIGITS
    && !runs.some(isItsOwn) ? last : null;
}

/** `onStart` hears every first key after a pause: the moment to remember
 *  what may have to be put back (a figure kept finer than its box shows
 *  it). `onScan` gets every code a scanner types on this page, with what
 *  `onStart` said as that code began. */
export function useScanner<Page>(
  onScan: (code: string, page: Page | undefined) => void, onStart?: () => Page,
): void {
  const now = useRef({ onScan, onStart });
  useEffect(() => { now.current = { onScan, onStart }; });
  useEffect(() => {
    // The last keys, a new run after every pause; none after a long one.
    let runs: Run<Page>[] = [];
    let at = 0;
    let typed: Key<Page>[] = [];
    let typedInto: Box | null = null;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Shift") return; // a capital letter
      if (e.repeat || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) {
        runs = [];
        typed = [];
        return;
      }
      const pause = e.timeStamp - at;
      if (pause > STOP) runs = [];
      if (e.key.length === 1) {
        const box = boxOf(document.activeElement);
        // From one box to another goes a person, never a scan.
        if (typedInto != null && typedInto !== box) {
          runs = [];
          typed = [];
        }
        if (runs.length === 0 || pause > PAUSE) {
          runs = [...runs.slice(-MOST_STOPS), {
            text: "", before: new Map(), page: now.current.onStart?.(),
          }];
        }
        const run = runs[runs.length - 1];
        if (box && !run.before.has(box)) run.before.set(box, box.value);
        run.text += e.key;
        typed = [...typed, {
          text: e.key, box, was: box?.value ?? "", page: run.page,
        }].slice(-LONGEST);
        at = e.timeStamp;
        // A picker holds no text: the page may send the cursor on to its
        // scan box at the first digit, which is the UPC's own.
        typedInto = box instanceof HTMLSelectElement ? null : box;
        return;
      }
      const scan = runs.length > 0 && (e.key === "Enter" || e.key === "Tab")
        ? scanIn(runs, typed, pause <= PAUSE) : null;
      runs = [];
      typed = [];
      if (scan == null) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      scan.before.forEach((text, box) => putBack(box, text));
      now.current.onScan(scan.text.trim(), scan.page);
    }
    // Before anything on the page hears the Enter.
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);
}
