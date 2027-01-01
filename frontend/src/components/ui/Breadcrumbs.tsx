import { Link } from "react-router-dom";

import { tokens } from "./tokens";
import { useT } from "../../i18n";
import { SAME_PAGE } from "../../lib/places";

/** Breadcrumb navigation trail — shows the user where they are
 *  and lets them jump back to any ancestor page.
 *
 *  ```tsx
 *  <Breadcrumbs crumbs={[
 *    { label: "Transfers", to: "/transfers" },
 *    { label: `Transfer #${id}` },
 *  ]} />
 *  ```
 *
 *  The last crumb is the current page (no link). Every other
 *  crumb is a `<Link>`. Especially important in the PWA
 *  standalone window where the browser back button is invisible.
 */
export function Breadcrumbs({ crumbs, back }: {
  crumbs: Array<{ label: string; to?: string }>;
  /** The page the person came from: a "Back to …" button leads the
   *  trail (components/PageCrumbs.tsx works it out). */
  back?: { label: string; to: string };
}) {
  const t = useT();
  if (crumbs.length === 0) return null;
  return (
    <div className="ds-trail">
      {back && (
        <Link to={back.to} state={SAME_PAGE} className="ds-back">
          <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
            <path d="M19 12H5" />
            <path d="M11 18l-6-6 6-6" />
          </svg>
          <span>{back.label}</span>
        </Link>
      )}
    <nav aria-label={t("common.breadcrumb")} style={barStyle}>
      <ol style={listStyle}>
        {crumbs.map((c, i) => {
          const isLast = i === crumbs.length - 1;
          return (
            <li key={i} style={itemStyle}>
              {i > 0 && <span style={sepStyle} aria-hidden="true">/</span>}
              {c.to && !isLast ? (
                <Link to={c.to} state={SAME_PAGE} style={linkStyle}>
                  {c.label}
                </Link>
              ) : (
                <span style={isLast ? currentStyle : linkStyle}>
                  {c.label}
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
    </div>
  );
}

const barStyle: React.CSSProperties = {
  fontSize: "0.8rem",
  fontFamily: tokens.fontBody,
};

const listStyle: React.CSSProperties = {
  display: "flex",
  flexWrap: "wrap",
  alignItems: "center",
  gap: "0.15rem",
  listStyle: "none",
  margin: 0,
  padding: 0,
};

const itemStyle: React.CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  gap: "0.15rem",
};

const sepStyle: React.CSSProperties = {
  color: tokens.textMuted,
  userSelect: "none",
  padding: "0 0.25rem",
};

const linkStyle: React.CSSProperties = {
  color: tokens.textMuted,
  textDecoration: "none",
};

const currentStyle: React.CSSProperties = {
  color: tokens.text,
  fontWeight: 500,
};
