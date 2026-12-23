import { useT } from "../i18n";
import styles from "./LoginShowcase.module.css";
import { StoreScene } from "./StoreScene";
import { ButtonLink } from "./ui";

/** The half of the home and sign-in pages beside the form: what
 *  DineroBook is, in two lines, and the store picture. */
export function LoginShowcase() {
  return (
    <div className={styles.panel}>
      <SitePitch />
      <StoreScene />
    </div>
  );
}

export function SitePitch() {
  const t = useT();
  return (
    <div>
      <h1 className={styles.title}>{t("site.headline")}</h1>
      <p className={styles.sub}>{t("site.sub")}</p>
    </div>
  );
}

/** The one call to action, worded the same everywhere. */
export function SiteStart({ tone = "secondary" }: { tone?: "primary" | "secondary" }) {
  const t = useT();
  return (
    <div className={styles.start}>
      <ButtonLink to="/signup" tone={tone} size="lg">{t("site.start")}</ButtonLink>
      <span className={styles.startNote}>{t("site.startNote")}</span>
    </div>
  );
}
