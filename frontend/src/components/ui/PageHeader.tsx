import type { ReactNode } from "react";

import { InfoTip } from "./InfoTip";
import { fontSize, tokens } from "./tokens";

/** Top-of-page header — h1 title + optional subtitle + slot for
 *  right-aligned actions. Use as the first child of ``<PageShell>``. */
export function PageHeader({
  title, tip, subtitle, actions,
}: {
  title: ReactNode;
  /** How the page works, behind the (i) after the title. `subtitle`
   *  is for facts about THIS record or period, never an explanation
   *  (UI-STANDARDS §1 "Explanations go behind the (i)"). */
  tip?: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header
      style={{
        // No extra marginBottom — PageShell's gap prop provides
        // the breathing room. Stops the cumulative spacing that
        // pushed the first content card down by ~3rem.
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: "1rem",
        flexWrap: "wrap",
        minHeight: "2.5rem",
      }}
    >
      {/* The title takes the spare room and a long subtitle wraps
          inside it, so the actions stay on the title's row until the
          window is too narrow for both (UI-STANDARDS §7). */}
      <div style={{ flex: "1 1 20rem", minWidth: 0 }}>
        <h1
          style={{
            fontFamily: tokens.fontDisplay,
            fontSize: "clamp(1.55rem, 3vw, 1.95rem)",
            fontWeight: 700,
            letterSpacing: "-0.015em",
            lineHeight: 1.15,
            margin: 0,
            // A name with no space in it (a file's) breaks on a phone
            // instead of running off the screen.
            overflowWrap: "break-word",
          }}
        >
          {title}
          {tip && <InfoTip text={tip} />}
        </h1>
        {subtitle && (
          <p
            style={{
              margin: "0.35rem 0 0",
              color: tokens.textMuted,
              fontSize: fontSize.sm,
              lineHeight: 1.3,
            }}
          >
            {subtitle}
          </p>
        )}
      </div>
      {actions && (
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            justifyContent: "flex-end",
            gap: "0.5rem",
            flexWrap: "wrap",
            flex: "0 1 auto",
            marginLeft: "auto",
          }}
        >
          {actions}
        </div>
      )}
    </header>
  );
}
