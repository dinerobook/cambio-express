import { DayExample } from "../components/DayExample";
import { SitePitch, SiteStart } from "../components/LoginShowcase";
import { SiteNav } from "../components/SiteNav";
import SiteSections from "../components/SiteSections";
import { useT } from "../i18n";
import { FEATURE_LINKS } from "../lib/siteNav";
import styles from "./Landing.module.css";

// /features: the details the home page leaves out, for someone who
// wants to read before trying. It opens for a signed-in person too
// (the site root sends them to their dashboard).
export default function Landing() {
  const t = useT();
  return (
    <>
      <SiteNav link={{ to: "/login", label: t("login.title") }} parts={FEATURE_LINKS} />
      <div className={styles.hero}>
        <div className={styles.heroInner}>
          <div className={styles.pitch}>
            <SitePitch />
            <SiteStart tone="primary" />
          </div>
          <DayExample />
        </div>
      </div>
      <SiteSections />
    </>
  );
}
