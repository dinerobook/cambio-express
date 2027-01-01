import type { ReactNode } from "react";

import { InfoTip } from "./InfoTip";
import { fontSize, space, tokens } from "./tokens";

/** Section header — h2 in the display font. Used standalone or
 *  inside ``<Section>``. */
export function SectionTitle({ children, tip, quiet = false }: {
  children: ReactNode;
  /** Small and muted: over a figure that says more than the title
   *  does (a Dashboard card). */
  quiet?: boolean;
  /** The explanation, behind the (i) after the title. */
  tip?: string;
}) {
  return (
    // `ds-section-title` spaces a title that opens a <Card> from
    // what follows it (ui.css). Cards have no gap of their own, so a
    // bare title sat on the first row of labels.
    <h2
      className="ds-section-title"
      style={{
        fontFamily: quiet ? tokens.fontBody : tokens.fontDisplay,
        fontSize: quiet ? fontSize.base : fontSize.lg,
        fontWeight: quiet ? 500 : 600,
        color: quiet ? tokens.textMuted : undefined,
        // margin lives in the class (ui.css) so the in-card spacing
        // rule can add to it; an inline margin would beat it.
      }}
    >
      {children}
      {tip && <InfoTip text={tip} />}
    </h2>
  );
}


/** Wrapper for a labelled section: optional title + right-aligned
 *  actions slot + a body. Children stack with ``space.md`` gap. */
export function Section({
  title, tip, actions, children,
}: {
  title?: ReactNode;
  tip?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    // `ds-section`: two Sections in one Card ("Basic info", then
    // "Contact") get a divider and room between them (ui.css) —
    // they used to touch, the second title on the last field.
    <section
      className="ds-section"
      style={{ display: "flex", flexDirection: "column", gap: space.md }}
    >
      {(title || actions) && (
        <header
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: space.lg,
            flexWrap: "wrap",
          }}
        >
          {title ? <SectionTitle tip={tip}>{title}</SectionTitle> : <span />}
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}
