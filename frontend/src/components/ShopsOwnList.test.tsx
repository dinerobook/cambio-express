import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import Gate from "./Gate";
import { ShopsOwnList } from "./ShopsOwnList";
import appSource from "../App.tsx?raw";
import { mockFetch } from "../test/fetchMock";
import { signInAs } from "../test/renderRoute";

// Setup → Categories is the money services' list; a shop has its own
// (owner, 2026-12-30). An old link has to reach it although a shop's
// Admin holds no box of the Monthly P&L.

function Where() {
  const { pathname, search } = useLocation();
  return <p>At {pathname}{search}</p>;
}

function open(features: string[] | null, permissions: string[]) {
  signInAs({ permissions });
  mockFetch({
    "GET /api/v2/auth/session-status": features ? { body: { features } } : { status: 500, body: {} },
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={["/account/categories"]}>
        <Routes>
          <Route
            path="/account/categories"
            element={<ShopsOwnList><Gate><p>The Monthly P&L's names</p></Gate></ShopsOwnList>}
          />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const SHOPS_LIST = "At /account/chart-of-accounts?tab=categories";
const REFUSED = "You don't have access to this page";

afterEach(() => { vi.unstubAllGlobals(); });

describe("the old Categories address", () => {
  it("opens the shop's own list, for people with no money services box", async () => {
    open(["module_day_close"], ["expense_categories.update"]);
    expect(await screen.findByText(SHOPS_LIST)).toBeInTheDocument();
  });

  it("stays the money services' page where they are on", async () => {
    open(["module_money_services", "module_day_close"], ["monthly.update"]);
    expect(await screen.findByText("The Monthly P&L's names")).toBeInTheDocument();
  });

  it("still refuses there who may not change them", async () => {
    open(["module_money_services", "module_day_close"], ["expense_categories.update"]);
    expect(await screen.findByRole("heading", { name: REFUSED })).toBeInTheDocument();
  });

  it("guesses nothing when the store's modules did not load", async () => {
    open(null, ["monthly.update"]);
    expect(await screen.findByText("The Monthly P&L's names")).toBeInTheDocument();
  });

  it("stands around that page's own check in the app", () => {
    expect(appSource).toMatch(
      /path="account\/categories"\s+element=\{<ShopsOwnList><Gate><Categories \/><\/Gate><\/ShopsOwnList>\}/);
  });
});
