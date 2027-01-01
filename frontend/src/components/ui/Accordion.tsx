import { useState, type MouseEvent, type ReactNode } from "react";

import { Card } from "./Card";
import { Caret } from "./Caret";
import styles from "./Accordion.module.css";

/** From the first press on, opening unfolds the body; a section that is
 *  open when the page comes is simply there. */
function unfold(e: MouseEvent<HTMLElement>) {
  const details = e.currentTarget.parentElement;
  if (details) details.dataset.unfolds = "";
}

/** A card that opens and closes: a one-line header (the caret, icon,
 *  title, a short line under it, pills or counts on the right)
 *  over a body shown when open. Built on `<details>` / `<summary>`,
 *  so the keyboard (Enter / Space on the header) and screen readers
 *  get it for free. Stack several in a column for a list of groups
 *  (Reports center categories, the superadmin store page's modules,
 *  roles and people).
 *
 *  Nothing clickable goes in the header (`meta` is for pills and
 *  counts): a button inside `<summary>` toggles the card too. Put
 *  actions at the top of the body.
 *
 *  `open` forces it open (a search hit); otherwise `defaultOpen`
 *  sets the first state and the person decides after that. */
export function Accordion({
  title, subtitle, icon, meta, children, defaultOpen = false, open,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  icon?: ReactNode;
  meta?: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  open?: boolean;
}) {
  // `defaultOpen` only ever opens the card: once it has been true it
  // stays so, and the person decides after that. Passing a value
  // that turns false (the store page's module group whose last
  // switch was just turned off) used to drop the `open` attribute
  // and snap the card shut under the person's click.
  const [opened, setOpened] = useState(defaultOpen);
  if (defaultOpen && !opened) setOpened(true);
  return (
    <Card padding="0">
      <details
        className={styles.details}
        open={open || opened || undefined}
      >
        <summary className={styles.summary} onClick={unfold}>
          <span className={styles.caret}><Caret /></span>
          {icon != null && (
            <span className={styles.icon} aria-hidden="true">{icon}</span>
          )}
          <span className={styles.heading}>
            <span className={styles.title}>{title}</span>
            {subtitle != null && (
              <span className={styles.subtitle}>{subtitle}</span>
            )}
          </span>
          {meta != null && <span className={styles.meta}>{meta}</span>}
        </summary>
        <div className={styles.body}>{children}</div>
      </details>
    </Card>
  );
}

/** A short section that opens and closes inside a card or a page,
 *  without a card of its own: the caret and one line of muted words
 *  ("Need a new link?") over a body in the panel box. The same
 *  `<details>` / `<summary>` and the same caret on the left as
 *  `<Accordion>` and an opening table row (UI-STANDARDS §5
 *  "Open and close"). For advanced or rarely used controls only:
 *  adding a thing opens a popup (invariant 25), never a disclosure.
 *
 *  `prominent`: a figure a person reads every day sits behind it (the
 *  Daily book's card brands), so the line is a full-size target
 *  (44 px, normal text, a border) instead of a muted one, and
 *  `summaryOpen` says what a click does now that it is open ("Hide
 *  card brands"). The caret still leads. */
export function Disclosure({
  summary, summaryOpen, children, defaultOpen = false, prominent = false,
}: {
  summary: ReactNode;
  summaryOpen?: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  prominent?: boolean;
}) {
  const [isOpen, setOpen] = useState(defaultOpen);
  return (
    <details
      className={styles.details}
      open={defaultOpen || undefined}
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary
        onClick={unfold}
        className={`${styles.plainSummary} ${prominent ? styles.prominentSummary : ""}`}
      >
        <span className={styles.caret}><Caret /></span>
        <span>{isOpen && summaryOpen != null ? summaryOpen : summary}</span>
      </summary>
      <div className={styles.plainBody}>{children}</div>
    </details>
  );
}
