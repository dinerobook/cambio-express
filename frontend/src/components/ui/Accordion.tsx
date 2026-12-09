import type { ReactNode } from "react";

import { Card } from "./Card";
import styles from "./Accordion.module.css";

/** A card that opens and closes: a one-line header (icon, title,
 *  a short line under it, pills or counts on the right, the caret)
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
          <span className={styles.caret} aria-hidden="true">
            <svg
              viewBox="0 0 24 24" stroke="currentColor" fill="none"
              strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
              width="14" height="14"
            >
              <polyline points="9 18 15 12 9 6" />
            </svg>
          </span>
        </summary>
        <div className={styles.body}>{children}</div>
      </details>
    </Card>
  );
}
