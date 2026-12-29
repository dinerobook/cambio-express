import { act, renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useTransactionLines, useTransactions } from "./posimport";
import { todayIso } from "../lib/datetime";

// The register sends its sales one by one: the Transactions page shows
// the next one by itself while its range reaches today.

const api = vi.fn();
vi.mock("../lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../lib/api")>();
  return { ...real, api: (...a: unknown[]) => api(...a) };
});

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  vi.useFakeTimers();
  api.mockReset().mockResolvedValue({ rows: [], total: 0, page: 1, total_pages: 1 });
});
afterEach(() => vi.useRealTimers());

const after = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

describe.each([
  ["the list", useTransactions],
  ["the Items tab", useTransactionLines],
])("%s", (_name, useRows) => {
  it("asks again while the range reaches today", async () => {
    const { unmount } = renderHook(
      () => useRows({ start: "2026-01-01", end: todayIso() }), { wrapper },
    );
    await after(1_000);
    expect(api).toHaveBeenCalledTimes(1);
    await after(60_000);
    expect(api).toHaveBeenCalledTimes(3);
    unmount();
  });

  it("asks once for days that are over", async () => {
    const { unmount } = renderHook(
      () => useRows({ start: "2026-01-01", end: "2026-01-02" }), { wrapper },
    );
    await after(120_000);
    expect(api).toHaveBeenCalledTimes(1);
    unmount();
  });
});
