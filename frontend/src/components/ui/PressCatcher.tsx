import { createPortal } from "react-dom";

/** Lies over the page while a panel is open, so a press beside the panel
 *  only closes it (Radix does that) and never also opens the row under
 *  the finger. The page still scrolls, and a message with its Undo stays
 *  within reach, which a Radix `modal` popover takes away. */
export function PressCatcher() {
  return createPortal(<div className="ds-press-catcher" aria-hidden="true" />, document.body);
}
