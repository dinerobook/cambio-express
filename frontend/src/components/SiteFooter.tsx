import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { useT } from "../i18n";
import { BrandLink } from "./BrandLink";
import styles from "./SiteFooter.module.css";

/** The foot of the home page and /features. `children`: the page's
 *  own links, before the two every page has. */
export function SiteFooter({ children }: { children?: ReactNode }) {
  const t = useT();
  return (
    <footer className={styles.footer}>
      <BrandLink />
      <span className={styles.links}>
        {children}
        <Link to="/privacy">{t("common.privacy")}</Link>
        <Link to="/login">{t("login.title")}</Link>
      </span>
    </footer>
  );
}
