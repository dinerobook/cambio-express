import { Alert, ButtonLink } from "./ui";
import { t, useT } from "../i18n";

/** Before the first count of a new store: a count and the register's
 *  sales are matched by the minute, so the store's timezone comes
 *  first. Someone who cannot open Store settings reads the words. */
export function TimezoneFirst() {
  useT(); // re-render on a language switch
  return (
    <Alert tone="warning">
      {t("count.timezoneFirst")}
      <div className="ds-alert-actions">
        <ButtonLink size="sm" tone="primary" to="/settings/general">
          {t("count.timezoneSet")}
        </ButtonLink>
      </div>
    </Alert>
  );
}
