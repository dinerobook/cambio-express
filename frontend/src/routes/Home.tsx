import { Navigate } from "react-router-dom";

import { RouteErrorBoundary } from "../components/RouteErrorBoundary";
import HomeSections from "../components/HomeSections";
import { getCurrentIdentity } from "../lib/auth";
import Login from "./Login";

// Site root (/app/). Most people who open the site are coming to
// sign in, so a signed-out visitor gets the sign-in form first, with
// the store picture beside it, then three pictures and the price
// (HomeSections). The details are on /features. A visitor who is
// already signed in goes straight to the dashboard; if their session
// has lapsed, RequireAuth there sends them back to sign in.
//
// The part under the form is imported with the page, not lazily: a
// lazy piece that fails to load reloads the whole page (main.tsx),
// under someone typing a password. If it breaks while drawing, only
// that part goes.
export default function Home() {
  if (getCurrentIdentity()) return <Navigate to="/dashboard" replace />;
  return (
    <Login
      below={(
        <RouteErrorBoundary routeName="home-sections" fallback={null}>
          <HomeSections />
        </RouteErrorBoundary>
      )}
    />
  );
}
