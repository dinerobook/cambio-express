import type { ReactNode } from "react";

import { Card } from "./Card";
import { Caret } from "./Caret";
import styles from "./Accordion.module.css";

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
  return (
    <Card padding="0">
      <details
        className={styles.details}
        open={open || defaultOpen || undefined}
      >
        <summary className={styles.summary}>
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
 *  adding a thing opens a popup (invariant 25), never a disclosure. */
export function Disclosure({
  summary, children, defaultOpen = false,
}: {
  summary: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
}) {
  return (
    <details className={styles.details} open={defaultOpen || undefined}>
      <summary className={styles.plainSummary}>
        <span className={styles.caret}><Caret /></span>
        <span>{summary}</span>
      </summary>
      <div className={styles.plainBody}>{children}</div>
    </details>
  );
}
