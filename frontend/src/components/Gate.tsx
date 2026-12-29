import { Navigate } from "react-router-dom";
import { useLocation } from "react-router-dom";

import { canAccessWith, findAccess, isStorePageForPlatform } from "../lib/access";
import { useSessionStatus } from "../api/account";
import { getCurrentIdentity, type IdentityClaims } from "../lib/auth";
import { homePathFor } from "../lib/home";
import { NoAccessPage, StorePageForPlatform } from "./ErrorPages";
import { Loading } from "./ui";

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
 *  The dashboard is where signing in puts everyone: a person whose
 *  role has no dashboard box did nothing wrong, so they go on to their
 *  own home page (`lib/home.ts`), never to a 403.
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
  if (!canAccessWith(identity, pathname)) {
    return pathname === "/dashboard"
      ? <Landing identity={identity} /> : <NoAccessPage />;
  }
  return <>{children}</>;
}

/** On to the person's home page, once the store's modules are known. */
function Landing({ identity }: { identity: IdentityClaims }) {
  const { state } = useLocation();
  const session = useSessionStatus();
  if (session.isLoading) return <Loading />;
  const home = homePathFor(identity, session.data?.features);
  // `state` may ask the shell to offer the person's other stores.
  return <Navigate to={home} state={state} replace />;
}
