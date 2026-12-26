import { useT } from "../i18n";
import { canAccess } from "../lib/access";
import { CHECK_DEVICES, CHECK_SETTINGS } from "./navConfig";
import { TabsBar, TabsLink } from "./ui";

/** The tabs of check cashing's Settings. A cashier may open Devices
 *  only: one page, no tabs. */
export function CheckSettingsTabs() {
  const t = useT();
  if (!canAccess(CHECK_SETTINGS)) return null;
  return (
    <TabsBar>
      <TabsLink to={CHECK_SETTINGS} end>{t("devices.tabRules")}</TabsLink>
      <TabsLink to={CHECK_DEVICES}>{t("devices.title")}</TabsLink>
    </TabsBar>
  );
}
