import type { ReactNode } from "react";

import { inDesktopApp } from "../lib/scanner";
import styles from "../routes/auth.module.css";
import { DeskAuthChrome } from "./DeskAuthChrome";
import { SiteNav } from "./SiteNav";

/** Shared chrome for every logged-out page (Login, TwoFactor,
 *  ForgotPassword, ResetPassword, Signup, ...).
 *  Renders the top bar (SiteNav) + the backdrop + the card. Children are
 *  the inner card contents (status pill, heading, form, etc.).
 *
 *  `aside` turns the page into two halves: the aside on the left,
 *  the card on the right. The card comes first in the markup, so
 *  on narrow screens (where the halves stack) and for keyboard and
 *  screen-reader users the form is still the first thing.
 *
 *  The nav carries the EN | ES language switch on every signed-out
 *  page (UI-STANDARDS §10).
 *
 *  `below` is more page under the card (the home page's pictures and
 *  price).
 *
 *  `document` is for long-form pages (the privacy policy): a wide,
 *  top-aligned card instead of the narrow centred form card.
 *
 *  Inside the Check Desk Windows app the same pages get that app's own
 *  look (DeskAuthChrome): no product panel, nothing about the back
 *  office. */
export function AuthChrome({
  navLink,
  aside,
  below,
  document = false,
  children,
}: {
  /** Right-side nav link. Pass `null` for no link. */
  navLink: { to: string; label: string } | null;
  aside?: ReactNode;
  below?: ReactNode;
  document?: boolean;
  children: ReactNode;
}) {
  if (inDesktopApp()) return <DeskAuthChrome navLink={navLink}>{children}</DeskAuthChrome>;
  return (
    <>
      <SiteNav link={navLink} />

      <div
        className={[
          styles.page, document && styles.pageDocument, below != null && styles.pageAbove,
        ].filter(Boolean).join(" ")}
      >
        <div className={styles.grid} aria-hidden="true" />
        <div className={styles.glow} aria-hidden="true" />

        {aside ? (
          <div className={styles.split}>
            <div className={`${styles.card} ${styles.splitCard}`}>
              {children}
            </div>
            <div className={styles.splitAside}>{aside}</div>
          </div>
        ) : (
          <div className={document ? `${styles.card} ${styles.cardDocument}` : styles.card}>
            {children}
          </div>
        )}
      </div>
      {below}
    </>
  );
}


/** "Status pill" — green-dot + uppercase label, sits at the top
 *  of the card. Used by every auth route to hint at flow state
 *  (PASSWORD RESET, ✓ EMAIL SENT, START YOUR TRIAL, etc.).
 *  Pass `tone="error"` for the red variant. */
export function StatusPill({
  children, tone,
}: {
  children: ReactNode;
  tone?: "neutral" | "error";
}) {
  const cls = tone === "error"
    ? `${styles.statusPill} ${styles.statusPillError}`
    : styles.statusPill;
  return (
    <div className={cls}>
      <span className={styles.pillDot} />
      <span className={styles.pillLabel}>{children}</span>
    </div>
  );
}
