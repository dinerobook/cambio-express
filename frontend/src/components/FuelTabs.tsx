import { TabsBar, TabsLink } from "./ui";
import { useT } from "../i18n";

/** The fuel book's two pages: the day, and its grades. */
export function FuelTabs() {
  const t = useT();
  return (
    <TabsBar>
      <TabsLink to="/fuel" end>{t("fuel.tab.daily")}</TabsLink>
      <TabsLink to="/fuel/grades">{t("fuel.tab.grades")}</TabsLink>
    </TabsBar>
  );
}
