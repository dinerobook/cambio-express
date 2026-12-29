import { useT } from "../i18n";
import { canDo } from "../lib/access";
import { ButtonLink, EmptyState } from "./ui";

/** Nobody has the payroll switch on: what the Time clock, the Schedule
 *  and "New entry" on Payroll say instead of an empty list, with the
 *  way there for whoever may change a person. */
export function NobodyOnPayroll() {
  const t = useT();
  return (
    <EmptyState
      title={t("payroll.nobodyOn")}
      body={t("payroll.nobodyOnBody")}
      cta={canDo("users.update")
        ? <ButtonLink to="/employees" size="sm">{t("payroll.openEmployees")}</ButtonLink>
        : undefined}
    />
  );
}
