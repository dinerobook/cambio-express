import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";

import { SettingsGeneral } from "./Settings";
import { ToastProvider } from "../components/ui/Toast";

// The transfer receipt's logo, footer and tax ID sit on General only
// while the superadmin has switched the store's ``transfer_receipt``
// on (owner, 2026-12-09: "on off ka switch").

const useStoreInfo = vi.fn();
const updateStoreInfo = vi.fn();
const useSessionStatus = vi.fn();

vi.mock("../api/account", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/account")>()),
  useStoreInfo: () => useStoreInfo(),
  updateStoreInfo: (...a: unknown[]) => updateStoreInfo(...a),
  useSessionStatus: () => useSessionStatus(),
}));

const STORE = {
  data: {
    referral_code: null,
    store: {
      id: 7, name: "Store", slug: "s", email: "", phone: "", address: "",
      plan: "basic", federal_tax_rate: 0, sales_tax_rate: 0,
      is_active: true, receipt_logo_url: "https://x.test/logo.png",
      receipt_footer: "Gracias", receipt_tax_id: "",
      timezone: "America/Chicago",
      timezone_choices: ["America/Chicago"],
      store_hours: [], enforce_business_hours: false,
      timeclock_require_passkey: false, timeclock_geofence_lat: null,
      timeclock_geofence_lng: null, timeclock_geofence_radius_m: 0,
      timeclock_require_geofence: false,
      timeclock_late_minutes_threshold: 5,
      legal_name: "", ein: "", business_address: "", mt_companies: [],
    },
  },
  isLoading: false, isError: false, refetch: vi.fn(),
};

function renderTab(features: string[]) {
  useSessionStatus.mockReturnValue({ data: { features } });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter><SettingsGeneral /></MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  window.localStorage.setItem("db.identity", JSON.stringify({
    user_id: 1, username: "u", full_name: "U", role: "admin", store_id: 7,
    permissions: ["settings.read", "settings.update"],
  }));
  useStoreInfo.mockReturnValue(STORE);
  updateStoreInfo.mockReset().mockResolvedValue({});
});

describe("Settings → General: the transfer receipt card", () => {
  it("is hidden while the store's receipt switch is off", () => {
    renderTab([]);
    expect(screen.queryByText("Transfer receipt")).toBeNull();
    expect(screen.queryByLabelText(/^Logo link/)).toBeNull();
  });

  it("shows the saved receipt fields and saves a change when on", async () => {
    renderTab(["transfer_receipt"]);
    expect(screen.getByText("Transfer receipt")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Logo link/)).toHaveValue("https://x.test/logo.png");
    expect(screen.getByLabelText(/^Footer/)).toHaveValue("Gracias");
    await userEvent.type(screen.getByLabelText(/^Tax ID on the receipt/), "12-345");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateStoreInfo).toHaveBeenCalledWith(
      expect.objectContaining({
        receipt_tax_id: "12-345", receipt_footer: "Gracias",
        receipt_logo_url: "https://x.test/logo.png",
      }),
    ));
  });
});
