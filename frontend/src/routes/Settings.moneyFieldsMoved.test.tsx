import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";

import { SettingsGeneral } from "./Settings";
import { ToastProvider } from "../components/ui/Toast";

// The transfer receipt (logo, footer, tax ID) and the federal
// remittance tax rate are Money services settings since 2026-12-14
// (Store settings → Money services, its own box). General no longer
// shows them, even where the receipt is switched on, and its save
// never sends them: a person with Store settings Edit but not Money
// services Edit must be able to save General.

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

describe("Settings → General: no Money services fields", () => {
  it("shows neither the receipt nor the federal tax rate, even with the receipt on", () => {
    renderTab(["transfer_receipt"]);
    expect(screen.queryByText("Transfer receipt")).toBeNull();
    expect(screen.queryByLabelText(/^Logo link/)).toBeNull();
    expect(screen.queryByText("Federal tax rate (%)")).toBeNull();
    // Sales tax stays: it is the retail register's.
    expect(screen.getByText("Sales tax rate (%)")).toBeInTheDocument();
  });

  it("saves General without any Money services field", async () => {
    renderTab(["transfer_receipt"]);
    await userEvent.type(screen.getByLabelText(/^Legal name/), " LLC");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateStoreInfo).toHaveBeenCalled());
    const body = updateStoreInfo.mock.calls[0][0] as Record<string, unknown>;
    for (const key of [
      "federal_tax_rate", "receipt_logo_url", "receipt_footer", "receipt_tax_id",
      "mt_companies", "transfer_countries",
    ]) {
      expect(body).not.toHaveProperty(key);
    }
    expect(body).toHaveProperty("sales_tax_rate");
  });
});
