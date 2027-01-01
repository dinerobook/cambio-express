import type { ReactNode } from "react";

/** Outer ``<main>`` element with consistent padding + max-width +
 *  flex column. Mounts the ``.ds-page`` fade-up animation class. */
export function PageShell({
  children, maxWidth = "100%", gap = "1.25rem",
}: {
  children: ReactNode;
  /** Override the default max-width. Most pages take the full
   *  100rem default; narrow forms (50-65rem) should set this
   *  explicitly so the inputs don't stretch awkwardly wide. */
  maxWidth?: string | number;
  /** Space between the page's blocks, the same on every page. Only a
   *  day book, where the whole day should fit, is tighter. */
  gap?: string | number;
}) {
  return (
    <main
      className="ds-page"
      style={{
        flex: 1,
        display: "flex",
        flexDirection: "column",
        // Slightly tighter horizontal padding + a more compact
        // top so PageHeader sits closer to the chrome and the
        // first card doesn't float in the middle of the screen.
        // The bottom leaves room for the round help button fixed in
        // the bottom-right corner (HelpCenter): scrolled to the end,
        // the last thing on the page — usually a form's Save — sits
        // above it instead of under it.
        padding: "1.5rem 1.5rem 5.5rem",
        maxWidth,
        margin: 0,
        width: "100%",
        boxSizing: "border-box",
        gap,
      }}
    >
      {children}
    </main>
  );
}
