import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CrashPage, NoAccessPage, StorePageForPlatform } from "./ErrorPages";
import { RouteErrorBoundary } from "./RouteErrorBoundary";
import NotFound from "../routes/NotFound";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { signInAs } from "../test/renderRoute";

// The whole-page states (owner, 2026-12-09): 404, 403, a store page
// opened by a platform login, and a page that crashed. Each says what
// happened and offers the way out, in English and Spanish.

afterEach(() => { setLanguage("en"); });

function inRouter(node: React.ReactNode) {
  return render(<MemoryRouter>{node}</MemoryRouter>);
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

  it("404 sends a signed-out visitor to sign in", () => {
    window.localStorage.removeItem("db.identity");
    inRouter(<NotFound />);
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
    render(
      <MemoryRouter>
        <Routes>
          <Route path="*" element={(
            <>
              <NotFound />
              <NoAccessPage />
              <StorePageForPlatform />
              <CrashPage onRetry={() => {}} />
            </>
          )} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("Página no encontrada")).toBeInTheDocument();
    expect(screen.getByText("No tiene acceso a esta página")).toBeInTheDocument();
    expect(screen.getByText("Esta página pertenece a una tienda")).toBeInTheDocument();
    expect(screen.getByText("Algo falló en esta página")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Abrir Tiendas" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["status.", "notFound."])).toEqual([]);
  });
});
