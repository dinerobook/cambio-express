import { Navigate } from "react-router-dom";

import { useSessionStatus } from "../api/account";
import { EXPENSE_CATEGORIES } from "../lib/expenses";
import { MONEY_SERVICES_MODULE } from "../lib/storeModules";
import { Loading } from "./ui";

/** Around Setup → Categories, the money services' list. A shop has its
 *  own (owner, 2026-12-30: two modules), so an old link or bookmark
 *  opens that one. It stands outside the page's `<Gate>`: a shop's
 *  people hold no box of the Monthly P&L, and would be refused first. */
export function ShopsOwnList({ children }: { children: React.ReactNode }) {
  const session = useSessionStatus();
  if (session.isLoading) return <Loading />;
  const features = session.data?.features;
  return features && !features.includes(MONEY_SERVICES_MODULE)
    ? <Navigate to={EXPENSE_CATEGORIES} replace /> : <>{children}</>;
}
