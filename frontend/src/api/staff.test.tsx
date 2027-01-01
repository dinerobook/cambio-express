import { afterEach, describe, expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { useStaffRole } from "./staff";
import { mockFetch } from "../test/fetchMock";

const client = new QueryClient();
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

afterEach(() => { vi.unstubAllGlobals(); client.clear(); });

describe("useStaffRole", () => {
  it("reads the role by its number", async () => {
    const calls = mockFetch({ "GET /api/v2/superadmin/staff-roles/3": { body: { role: { id: 3 } } } });
    const { result } = renderHook(() => useStaffRole(3), { wrapper });
    await waitFor(() => expect(result.current.data).toEqual({ role: { id: 3 } }));
    expect(calls).toHaveLength(1);
  });

  it("asks nothing for an address that holds no number, and is not loading", () => {
    const calls = mockFetch({});
    const { result } = renderHook(() => useStaffRole(Number("employee")), { wrapper });
    expect(result.current.isLoading).toBe(false);
    expect(calls).toHaveLength(0);
  });
});
