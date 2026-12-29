import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CrashPage, NoAccessPage, StorePageForPlatform } from "./ErrorPages";
import { RouteErrorBoundary } from "./RouteErrorBoundary";
import NotFound from "../routes/NotFound";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { mockFetch } from "../test/fetchMock";
import { signInAs } from "../test/renderRoute";

// The whole-page states (owner, 2026-12-09): 404, 403, a store page
// opened by a platform login, and a page that crashed. Each says what
// happened and offers the way out, in English and Spanish.

afterEach(() => { setLanguage("en"); vi.unstubAllGlobals(); });

function inRouter(node: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("error pages", () => {
  it("404 sends a signed-in person to their own home page", () => {
    signInAs({ role: "employee", permissions: ["transfers.read"] });
    inRouter(<NotFound />);
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
    expect(screen.getByText("404")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to my home page" }))
      .toHaveAttribute("href", "/transfers");
  });

  it("never sends a person home to a page the store switched off", async () => {
    signInAs({ role: "employee", permissions: ["fuel.read", "transfers.read"] });
    mockFetch({ "GET /api/v2/auth/session-status": { body: { features: ["module_day_close", "fuel_book"] } } });
    inRouter(<NoAccessPage />);
    await waitFor(() => expect(screen.getByRole("link", { name: "Go to my home page" }))
      .toHaveAttribute("href", "/fuel"));
  });

  it("404 sends a signed-out visitor to sign in", () => {
    window.localStorage.removeItem("db.identity");
    const calls = mockFetch({});
    inRouter(<NotFound />);
    // Nothing is asked for them: a refused call would throw them out.
    expect(calls).toEqual([]);
    expect(screen.getByRole("link", { name: /sign in/i })).toHaveAttribute("href", "/login");
  });

  it("a platform staff login without Stores is sent home instead", () => {
    signInAs({ role: "staff", store_id: null, permissions: ["sa_tickets.read"] });
    inRouter(<StorePageForPlatform />);
    expect(screen.queryByRole("link", { name: "Open Stores" })).toBeNull();
    expect(screen.getByText(/nothing to show here/)).toBeInTheDocument();
  });

  it("the crash page tries again without a reload", async () => {
    let boom = true;
    function Flaky() {
      if (boom) throw new Error("render failed");
      return <p>Drawn again</p>;
    }
    vi.spyOn(console, "error").mockImplementation(() => {});
    inRouter(<RouteErrorBoundary><Flaky /></RouteErrorBoundary>);
    expect(screen.getByRole("heading", { name: "Something broke on this page" }))
      .toBeInTheDocument();
    boom = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(screen.getByText("Drawn again")).toBeInTheDocument();
  });

  it("every page reads in Spanish", () => {
    signInAs({ role: "superadmin", store_id: null, permissions: [] });
    setLanguage("es");
    inRouter(
      <Routes>
        <Route path="*" element={(
          <>
            <NotFound />
            <NoAccessPage />
            <StorePageForPlatform />
            <CrashPage onRetry={() => {}} />
          </>
        )} />
      </Routes>,
    );
    expect(screen.getByText("Página no encontrada")).toBeInTheDocument();
    expect(screen.getByText("No tiene acceso a esta página")).toBeInTheDocument();
    expect(screen.getByText("Esta página pertenece a una tienda")).toBeInTheDocument();
    expect(screen.getByText("Algo falló en esta página")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Abrir Tiendas" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["status.", "notFound."])).toEqual([]);
  });
});
