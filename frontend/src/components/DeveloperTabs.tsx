import { TabsBar, TabsLink } from "./ui";
import { useT } from "../i18n";

/** Developer → Files, one tab per Passport folder (owner,
 *  2026-12-25): BOOutBox is what the register wrote for the back
 *  office, BOInBox what a back office wrote for the register. The
 *  names are Passport's own, the same in every language. */
export function DeveloperTabs() {
  const t = useT();
  return (
    <TabsBar>
      <TabsLink to="/developer/files" end>{t("dev.tab.outbox")}</TabsLink>
      <TabsLink to="/developer/files/boinbox">{t("dev.tab.inbox")}</TabsLink>
    </TabsBar>
  );
}
