import type { ReactNode } from "react";

import { fontSize, space, tokens } from "./tokens";

/** Inline "no rows" / "loading" / "error" message centered in a
 *  small block. For richer states use ``<EmptyState>`` (icon +
 *  CTA) or ``<ErrorState>`` (retry button). */
export function Empty({
  children, error,
}: {
  children: ReactNode;
  /** Renders the message in `--db-negative` for failure cases. */
  error?: boolean;
}) {
  return (
    <p
      style={{
        margin: 0,
        padding: "2rem 0",
        textAlign: "center",
        color: error ? tokens.negative : tokens.textMuted,
        fontSize: fontSize.base,
      }}
    >
      {children}
    </p>
  );
}


/** Full block empty state with icon + title + body + optional CTA.
 *  Use when the WHOLE region (a table, a card body, a tab pane)
 *  has zero content, not for inline "Loading…" messages.
 *
 *  Visual language (Linear / Notion / shadcn): empty isn't a
 *  failure or a celebration — it's just neutral.  The icon container
 *  uses a muted surface tint instead of the neon accent it had
 *  before so empty tables don't shout "look at me" the moment they
 *  load.  Neon stays reserved for active / selected state across
 *  the SPA. */
export function EmptyState({
  icon, title, body, cta,
}: {
  /** Inline SVG node (24x24 ideally). Defaults to inbox glyph. */
  icon?: ReactNode;
  title: ReactNode;
  body?: ReactNode;
  /** What to do next: a <Button> or <Link>, or two side by side. */
  cta?: ReactNode;
}) {
  return (
    <div
      style={{
        textAlign: "center",
        padding: "2.5rem 1.5rem",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: space.sm,
      }}
    >
      <span
        style={{
          width: "2.75rem", height: "2.75rem",
          borderRadius: "0.7rem",
          background: tokens.surface3,
          border: `1px solid ${tokens.border}`,
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          color: tokens.textMuted,
          marginBottom: space.xs,
        }}
        aria-hidden
      >
        {icon ?? <DefaultEmptyIcon />}
      </span>
      <div style={{ fontWeight: 600, fontSize: fontSize.lg }}>{title}</div>
      {body && (
        <div
          style={{
            color: tokens.textMuted,
            maxWidth: "32rem",
            fontSize: fontSize.sm,
            lineHeight: 1.5,
          }}
        >
          {body}
        </div>
      )}
      {cta && (
        <div
          style={{
            marginTop: space.sm, display: "flex", flexWrap: "wrap",
            justifyContent: "center", gap: space.sm,
          }}
        >
          {cta}
        </div>
      )}
    </div>
  );
}

function DefaultEmptyIcon() {
  return (
    <svg viewBox="0 0 24 24" width="22" height="22"
         stroke="currentColor" fill="none" strokeWidth={2}
         strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/>
      <path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>
    </svg>
  );
}
