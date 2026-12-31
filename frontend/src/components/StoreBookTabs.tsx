import { useSearchParams } from "react-router-dom";

import { canAccess } from "../lib/access";
import { TabsBar, TabsLink } from "./ui";
import { useT } from "../i18n";

/** The store daily book's two pages: its days, and what the store paid
 *  or earned outside the register (owner, 2026-12-30). Each shows to
 *  whoever may open it, on the month that is open. */
export function StoreBookTabs() {
  const t = useT();
  const [sp] = useSearchParams();
  // One tab alone is no choice: the calendar stays as it was.
  if (!canAccess("/store-book/expenses")) return null;
  const month = new URLSearchParams();
  for (const key of ["year", "month"]) {
    const value = sp.get(key);
    if (value) month.set(key, value);
  }
  const at = month.size > 0 ? `?${month}` : "";
  return (
    <TabsBar>
      <TabsLink to={`/store-book${at}`} end>{t("sb.tab.daily")}</TabsLink>
      <TabsLink to={`/store-book/expenses${at}`}>{t("sb.tab.expenses")}</TabsLink>
    </TabsBar>
  );
}
