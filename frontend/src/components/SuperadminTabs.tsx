import { TabsBar, TabsLink } from "./ui";
import { useT } from "../i18n";

// A platform page with parts of its own shows them as route tabs
// under its header, never as a second sidebar item (owner,
// 2026-12-01). Each tab has its own URL, and a tab the person may
// not open hides itself (TabsLink reads lib/access.ts).

/** Stores: the list, and the stores still in setup. */
export function StoresTabs() {
  const t = useT();
  return (
    <TabsBar>
      <TabsLink to="/superadmin/stores" end>{t("saTabs.allStores")}</TabsLink>
      <TabsLink to="/superadmin/setup-progress">{t("saTabs.setupProgress")}</TabsLink>
    </TabsBar>
  );
}

/** Billing: subscriptions and deletions, and Stripe discount codes. */
export function BillingTabs() {
  const t = useT();
  return (
    <TabsBar>
      <TabsLink to="/superadmin/billing" end>{t("saTabs.overview")}</TabsLink>
      <TabsLink to="/superadmin/discounts">{t("saTabs.discounts")}</TabsLink>
    </TabsBar>
  );
}
