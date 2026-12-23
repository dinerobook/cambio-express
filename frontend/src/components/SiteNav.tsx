import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { useT } from "../i18n";
import type { SiteNavLink } from "../lib/siteNav";
import styles from "../routes/auth.module.css";
import { BrandLink } from "./BrandLink";
import { LanguageSwitch } from "./LanguageSwitch";

/** The top bar of every page a person sees before signing in: brand,
 *  the EN | ES switch (UI-STANDARDS §10), the page's own link.
 *  `parts` adds links to the parts of a longer page; they hide on a
 *  narrow screen, where the page is one scroll anyway. */
export function SiteNav({ link, parts = [] }: {
  link: { to: string; label: ReactNode } | null;
  parts?: SiteNavLink[];
}) {
  const t = useT();
  return (
    <nav className={styles.nav} aria-label={t("site.nav.aria")}>
      <BrandLink />
      <div className={styles.navEnd}>
        {parts.length > 0 && (
          <div className={styles.navSections}>
            {parts.map((s) => (
              <a key={s.href} href={s.href} className={styles.navLink}>{t(s.label)}</a>
            ))}
          </div>
        )}
        <LanguageSwitch />
        {link && <Link to={link.to} className={styles.navLink}>{link.label}</Link>}
      </div>
    </nav>
  );
}
