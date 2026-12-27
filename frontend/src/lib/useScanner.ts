import { useEffect, useRef } from "react";

// A barcode scanner is a keyboard that types very fast and then presses
// Enter. It types wherever the cursor happens to be: into the cost that
// was just typed, or "on" a popup's button, which its Enter then
// presses. This hears a scan anywhere on the page, keeps its keys from
// doing anything there and hands the code over.

/** The longest pause between two keys of a scan, in milliseconds. Most
 *  scanners need 10 to 30, and the computer's clock adds up to 16;
 *  nobody types six keys in a row this fast. */
const PAUSE = 70;
const SHORTEST = 6;
/** Letters may be part of a code; a word typed fast is none. */
const FEWEST_DIGITS = 4;

type Box = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;

interface Run {
  text: string;
  /** When its last key came, and into which box. */
  at: number;
  box: Box | null;
  /** The boxes it was typed into, as they were before it. */
  before: Map<Box, string>;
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

/** The barcode of the paper itself, scanned into the empty box that
 *  asks for it (`data-own-scan`): that one stays where it is. */
const isItsOwn = (box: Box, before: string) =>
  box.dataset.ownScan != null && before === "";

/** `onScan` gets every code a scanner types on this page, `onStart` every
 *  first key after a pause: the moment to remember what may have to be
 *  put back (a figure kept finer than its box shows it). */
export function useScanner(
  onScan: (code: string) => void, onStart?: () => void,
): void {
  const now = useRef({ onScan, onStart });
  useEffect(() => { now.current = { onScan, onStart }; });
  useEffect(() => {
    let run: Run | null = null;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Shift") return; // a capital letter
      if (e.repeat || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) {
        run = null;
        return;
      }
      const goesOn = run != null && e.timeStamp - run.at <= PAUSE;
      if (e.key.length === 1) {
        const box = boxOf(document.activeElement);
        // From one box to another goes a person, never a scan.
        if (run == null || !goesOn || (run.box != null && run.box !== box)) {
          run = { text: "", at: 0, box: null, before: new Map() };
          now.current.onStart?.();
        }
        if (box && !run.before.has(box)) run.before.set(box, box.value);
        run.text += e.key;
        run.at = e.timeStamp;
        run.box = box;
        return;
      }
      const done = goesOn && (e.key === "Enter" || e.key === "Tab") ? run : null;
      run = null;
      if (done == null || done.text.length < SHORTEST
        || done.text.replace(/\D/g, "").length < FEWEST_DIGITS
        || [...done.before].some(([box, text]) => isItsOwn(box, text))) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      done.before.forEach((text, box) => putBack(box, text));
      now.current.onScan(done.text.trim());
    }
    // Before anything on the page hears the Enter.
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);
}
