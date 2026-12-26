import { useT, type MessageKey } from "../i18n";
import { CHECK_DESK_INSTALLER, SCANNER_DRIVER_PAGE } from "../lib/scanner";
import styles from "./GetCheckDesk.module.css";
import { ButtonLink } from "./ui";

const STEPS: MessageKey[] = ["desk.get1", "desk.get2", "desk.get3"];

/** Get the Check Desk Windows app: the download and what to do with it.
 *  One block for every place that offers it (Money services, and check
 *  cashing opened in a browser). The app keeps itself current. */
export function GetCheckDesk() {
  const t = useT();
  return (
    <div className={styles.block}>
      <ol className={styles.steps}>
        {STEPS.map((key) => <li key={key}>{t(key)}</li>)}
        <li>
          {t("desk.get4")}{" "}
          <a href={SCANNER_DRIVER_PAGE} target="_blank" rel="noreferrer">{t("desk.driver")}</a>
        </li>
      </ol>
      <div>
        <ButtonLink href={CHECK_DESK_INSTALLER} tone="primary">{t("checkCashing.downloadApp")}</ButtonLink>
      </div>
      <p className={styles.note}>{t("desk.updatesItself")}</p>
    </div>
  );
}
