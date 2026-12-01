import { TabsBar, TabsLink } from "./ui";
import { useT } from "../i18n";

/** The Staff page's two tabs: the people, and their roles. A tab
 *  the person may not open hides itself (TabsLink reads access.ts). */
export function StaffTabs() {
  const t = useT();
  return (
    <TabsBar>
      <TabsLink to="/superadmin/staff" end>{t("staff.tab.people")}</TabsLink>
      <TabsLink to="/superadmin/staff/roles">{t("staff.tab.roles")}</TabsLink>
    </TabsBar>
  );
}
