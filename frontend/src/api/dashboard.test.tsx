import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it } from "vitest";

import { NO_CARDS, useDashboardSummary } from "./dashboard";
import { setCurrentIdentity } from "../lib/auth";
import { mockFetch } from "../test/fetchMock";
import { TEST_ADMIN } from "../test/setup";

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

describe("useDashboardSummary", () => {
  beforeEach(() => { setCurrentIdentity({ ...TEST_ADMIN, role: "employee" }); });

  it("asks as today's page does, so a card that is not theirs is null", async () => {
    const calls = mockFetch({ "GET /api/v2/dashboard/summary": { body: {} } });
    const { result } = renderHook(useDashboardSummary, { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(calls.map((c) => c.path)).toEqual(["/api/v2/dashboard/summary?one=1"]);
  });

  it("reads a server from before the one Dashboard", async () => {
    // What it sent an Employee: no `kpis`, no lists of the store's.
    const day = {
      view: "day", today: "2026-12-30", modules: ["module_money_services"],
      register: null, store_sales: { date: "2026-12-30", amount: 12 },
      today_transfers: [], totals: { sent: 0, paid_out: 0, fees: 0, count: 0 },
    };
    mockFetch({ "GET /api/v2/dashboard/summary": { body: day } });
    const { result } = renderHook(useDashboardSummary, { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual({ ...NO_CARDS, ...day });
  });
});
