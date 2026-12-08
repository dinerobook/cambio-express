import { TabsBar, TabsLink } from "./ui";
import { useT } from "../i18n";

/** The superadmin's one Users page (owner, 2026-12-05): store logins
 *  (the Users tab, owner 2026-12-07: "uska naam toh users ana
 *  chiya"), the team, and the team's roles. Three routes behind one tab bar; a
 *  tab the person may not open hides itself (TabsLink reads
 *  access.ts), and the sidebar's Users link opens the first one they
 *  may (`alt` in navConfig). */
export function UsersTabs() {
  const t = useT();
  return (
    <TabsBar>
      <TabsLink to="/superadmin/users" end>{t("users.tab.users")}</TabsLink>
      <TabsLink to="/superadmin/staff" end>{t("users.tab.team")}</TabsLink>
      <TabsLink to="/superadmin/staff/roles">{t("users.tab.teamRoles")}</TabsLink>
    </TabsBar>
  );
}
