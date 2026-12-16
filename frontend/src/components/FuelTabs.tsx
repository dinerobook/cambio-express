import { TabsBar, TabsLink } from "./ui";
import { useT } from "../i18n";

/** The fuel book's pages: the day, its invoices, and its grades. */
export function FuelTabs() {
  const t = useT();
  return (
    <TabsBar>
      <TabsLink to="/fuel" end>{t("fuel.tab.daily")}</TabsLink>
      <TabsLink to="/fuel/invoices">{t("fuel.tab.invoices")}</TabsLink>
      <TabsLink to="/fuel/payments">{t("fuel.tab.payments")}</TabsLink>
      <TabsLink to="/fuel/grades">{t("fuel.tab.grades")}</TabsLink>
    </TabsBar>
  );
}
