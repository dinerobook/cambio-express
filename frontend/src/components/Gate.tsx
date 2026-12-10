import { Navigate } from "react-router-dom";
import { useLocation } from "react-router-dom";

import {
  canAccessWith, findAccess, homePathFor, isStorePageForPlatform,
} from "../lib/access";
import { getCurrentIdentity } from "../lib/auth";
import { NoAccessPage, StorePageForPlatform } from "./ErrorPages";

/** Route guard driven by `lib/access.ts`.
 *
 *  Wrap every authed route's element in `<Gate>`; it looks the
 *  current URL up in `ROUTE_ACCESS`. Because the link primitives read
 *  the same table, a person who is refused here clicked nothing we
 *  rendered — a bookmark, a typed URL, or a link from outside — so
 *  they get a page that says why, with the way home (owner,
 *  2026-12-09), never a silent jump to the dashboard:
 *  - a platform login (superadmin, staff) on one store's page: "This
 *    page belongs to a store", with Stores (where Sign in as is);
 *  - anyone else without the page's access: the 403 page.
 *
 *  A route with no entry is refused rather than allowed: the
 *  coverage test in `access.test.ts` should catch that first, but
 *  fail-closed is the right default for a guard. */
export default function Gate({ children }: { children: React.ReactNode }) {
  const { pathname } = useLocation();
  const identity = getCurrentIdentity();
  if (!identity) return <Navigate to="/login" replace />;
  if (findAccess(pathname) === undefined) return <NoAccessPage />;
  if (isStorePageForPlatform(identity, pathname)) {
    // The old landing page of every login: a platform login is sent
    // on to its own home rather than told off.
    if (pathname === "/dashboard") {
      return <Navigate to={homePathFor(identity)} replace />;
    }
    return <StorePageForPlatform />;
  }
  if (!canAccessWith(identity, pathname)) return <NoAccessPage />;
  return <>{children}</>;
}
