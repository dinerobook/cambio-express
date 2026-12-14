import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAchDayStates } from "./batches";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";

// The daily book's ACH pill reads the day's pulls only for someone
// who may read ACH batches, only while the Services box is open, and
// shows nothing while the store's switch is off.

const api = vi.fn();
vi.mock("../lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../lib/api")>();
  return { ...real, api: (...a: unknown[]) => api(...a) };
});

const STATE = {
  company: "Intermex", stream: "transfers", schedule_id: 1,
  scheduled_on: "2026-12-14", bank_day: "2026-12-14", status: "reconciled",
};

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  api.mockReset().mockResolvedValue({ enabled: true, states: [STATE] });
});

describe("useAchDayStates", () => {
  it("reads the day's pulls", async () => {
    const { result } = renderHook(() => useAchDayStates("2026-12-10", true), { wrapper });
    await waitFor(() => expect(result.current).toHaveLength(1));
    expect(api).toHaveBeenCalledWith("/api/v2/batches/ach/day?day=2026-12-10");
  });

  it("asks nothing while the box is closed", () => {
    const { result } = renderHook(() => useAchDayStates("2026-12-10", false), { wrapper });
    expect(result.current).toEqual([]);
    expect(api).not.toHaveBeenCalled();
  });

  it("asks nothing without batches.read", () => {
    setCurrentIdentity({
      ...TEST_ADMIN,
      permissions: TEST_ADMIN.permissions.filter((p) => p !== "batches.read"),
    });
    const { result } = renderHook(() => useAchDayStates("2026-12-10", true), { wrapper });
    expect(result.current).toEqual([]);
    expect(api).not.toHaveBeenCalled();
  });

  it("shows nothing while the switch is off", async () => {
    api.mockResolvedValue({ enabled: false, states: [] });
    const { result } = renderHook(() => useAchDayStates("2026-12-10", true), { wrapper });
    await waitFor(() => expect(api).toHaveBeenCalled());
    expect(result.current).toEqual([]);
  });
});
