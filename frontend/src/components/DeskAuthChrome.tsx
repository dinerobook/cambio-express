import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { useT, type MessageKey } from "../i18n";
import { BRAND_NAME } from "../lib/brand";
import styles from "./DeskAuthChrome.module.css";
import { LanguageSwitch } from "./LanguageSwitch";

const STEPS: MessageKey[] = ["desk.step1", "desk.step2", "desk.step3"];

/** Every signed-out page inside the Check Desk Windows app (AuthChrome
 *  picks it). A counter program, not the website: its own mark, a check
 *  going through the scanner, and the form in a full-height panel. */
export function DeskAuthChrome({ navLink, children }: {
  navLink: { to: string; label: string } | null;
  children: ReactNode;
}) {
  const t = useT();
  return (
    <div className={styles.window}>
      <main className={styles.form}>
        <div className={styles.top}>
          {navLink && <Link to={navLink.to} className={styles.link}>{navLink.label}</Link>}
          <LanguageSwitch />
        </div>
        <div className={styles.body}>{children}</div>
      </main>
      <section className={styles.counter}>
        <div className={styles.brand}>
          <img src="/static/check-desk-logo.svg" alt="" className={styles.mark} />
          <span>
            <span className={styles.name}>Check Desk</span>
            <span className={styles.by}>{t("desk.by", { brand: BRAND_NAME })}</span>
          </span>
        </div>
        <CheckInScanner />
        <div>
          <h1 className={styles.title}>{t("desk.headline")}</h1>
          <ol className={styles.steps}>
            {STEPS.map((key) => <li key={key}>{t(key)}</li>)}
          </ol>
        </div>
      </section>
    </div>
  );
}

/** A picture only: a paper check with its MICR line, half in the
 *  scanner's slot. */
function CheckInScanner() {
  return (
    <div className={styles.scene} aria-hidden="true">
      <div className={styles.paper}>
        <span className={styles.line} style={{ width: "34%" }} />
        <span className={styles.line} style={{ width: "22%" }} />
        <span className={styles.amount}>$ 1,248.50</span>
        <span className={styles.rule} />
        <span className={styles.micr}>
          <i />111000025<i />&nbsp; 4400 123456<i />&nbsp; 0232
        </span>
      </div>
      <div className={styles.slot} />
    </div>
  );
}
