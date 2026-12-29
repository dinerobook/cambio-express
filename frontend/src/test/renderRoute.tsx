// Render a route the way the app shell does: a fresh QueryClient (no
// retries, so a failed load shows its error state at once), the toast
// host, and a MemoryRouter positioned at `at` with the element mounted
// on `path` (so `useParams` sees the URL's params). Any navigation
// away lands on a route that prints "Navigated to <path>".
import { lazy, Suspense, type ReactElement } from "react";
import { render } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryRouter, MemoryRouter, Route, RouterProvider, Routes,
} from "react-router-dom";

import { UnsavedChangesHost } from "../components/UnsavedChangesHost";
import { ToastProvider } from "../components/ui/Toast";
import { setCurrentIdentity, type IdentityClaims } from "../lib/auth";
import { Elsewhere } from "./Elsewhere";
import { TEST_ADMIN } from "./setup";

export function renderRoute(
  element: ReactElement,
  { path = "/", at = path }: { path?: string; at?: string } = {},
) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[at]}>
          <Routes>
            <Route path={path} element={element} />
            <Route path="*" element={<Elsewhere />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

/** Sign in as the test admin with some fields changed, or some
 *  rights taken away (`without`) or added (`also`: a box a store's
 *  Admin holds only once the platform gives it, like every Delete in
 *  Retail). */
export function signInAs(
  overrides: Partial<IdentityClaims> & { without?: string[]; also?: string[] } = {},
): void {
  const { without = [], also = [], ...rest } = overrides;
  setCurrentIdentity({
    ...TEST_ADMIN,
    ...rest,
    permissions: [...(rest.permissions ?? TEST_ADMIN.permissions), ...also].filter(
      (p) => !without.includes(p),
    ),
  });
}

/** A page whose file is still on its way (a slow connection): the app
 *  keeps the old one on the screen until it is there. */
const StillLoading = lazy(() => new Promise<never>(() => {}));

/** Like renderRoute, but on a data router with the app's
 *  <UnsavedChangesHost>, the way main.tsx + App mount pages — so a
 *  test can leave the page (`router.navigate("/elsewhere")`, the
 *  sidebar's path) and see the unsaved-changes prompt. */
export function renderRouteWithGuard(
  element: ReactElement,
  { path = "/", at = path, from, state, slow = false }: {
    path?: string; at?: string;
    /** What the page it came from handed along (`location.state`). */
    state?: unknown;
    /** A page in history before `at`, so the back button has somewhere to go. */
    from?: string;
    /** The next page never arrives, so this one stays to be looked at. */
    slow?: boolean;
  } = {},
) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const router = createMemoryRouter(
    [{
      path: "*",
      element: (
        <Suspense>
          <Routes>
            <Route path={path} element={element} />
            <Route path="*" element={slow ? <StillLoading /> : <Elsewhere />} />
          </Routes>
          <UnsavedChangesHost />
        </Suspense>
      ),
    }],
    { initialEntries: [...(from ? [from] : []), state == null ? at : { pathname: at, state }] },
  );
  const result = render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <RouterProvider router={router} />
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { ...result, router };
}
