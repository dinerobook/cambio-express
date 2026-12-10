import { TabsBar, TabsLink } from "./ui";
import { useT } from "../i18n";

/** The superadmin's Team page (System → Team, owner 2026-12-09): the
 *  team and the team's roles, two routes behind one tab bar. A tab
 *  the person may not open hides itself (TabsLink reads access.ts),
 *  and the sidebar's Team link opens the first one they may (`alt`
 *  in navConfig). Store logins are their own page, Customers → Users. */
export function TeamTabs() {
  const t = useT();
  return (
    <TabsBar>
      <TabsLink to="/superadmin/staff" end>{t("users.tab.team")}</TabsLink>
      <TabsLink to="/superadmin/staff/roles">{t("users.tab.teamRoles")}</TabsLink>
    </TabsBar>
  );
}
