import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AccountSessions from "./AccountSessions";
import type { ActiveSessionRow } from "../api/account";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";

// Devices page (Account → Devices): every browser the person is signed
// in on, on the kit <DataTable>. The current one is marked and has no
// Sign out; any other signs out on click, and a refusal says so.
// "Sign out everywhere else" asks first. Below, the store's register
// computers: Connect a computer (a code to type or scan) and the
// connected ones, each revocable after a question.

let state: {
  data?: { sessions: ActiveSessionRow[] };
  isLoading: boolean; isError: boolean; error?: unknown;
};
const refetch = vi.fn();
const revokeSession = vi.fn();
const revokeOtherSessions = vi.fn();

let keys: Array<{
  id: number; label: string; created_at: string;
  last_used_at: string | null; revoked: boolean;
}>;
const createAgentPairing = vi.fn();
const revokeAgentKey = vi.fn();
const getAdvancedCode = vi.fn();
const renewAdvancedCode = vi.fn();

vi.mock("../api/superadmin", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/superadmin")>(),
  getAdvancedCode: () => getAdvancedCode(),
  renewAdvancedCode: () => renewAdvancedCode(),
}));

vi.mock("../api/posimport", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/posimport")>();
  return {
    ...real,
    useAgentKeys: () => ({
      data: { keys }, isLoading: false, isError: false, refetch: vi.fn(),
    }),
    createAgentPairing: () => createAgentPairing(),
    revokeAgentKey: (id: number) => revokeAgentKey(id),
  };
});

vi.mock("../api/account", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/account")>();
  return {
    ...real,
    useActiveSessions: () => ({ ...state, refetch }),
    revokeSession: (...a: unknown[]) => revokeSession(...a),
    revokeOtherSessions: () => revokeOtherSessions(),
  };
});

function session(id: string, over: Partial<ActiveSessionRow> = {}): ActiveSessionRow {
  return {
    session_id: id,
    user_agent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/120.0 Safari/537.36",
    ip_address: "203.0.113.7",
    is_current: false,
    started_at: "2026-11-01T12:00:00",
    last_used_at: "2026-11-05T12:00:00",
    expires_at: "2026-12-01T12:00:00",
    ...over,
  };
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/account/sessions"]}>
          <AccountSessions />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

describe("AccountSessions", () => {
  beforeEach(() => {
    refetch.mockReset();
    revokeSession.mockReset();
    revokeOtherSessions.mockReset();
    createAgentPairing.mockReset();
    revokeAgentKey.mockReset();
    getAdvancedCode.mockReset();
    renewAdvancedCode.mockReset();
    setCurrentIdentity(TEST_ADMIN);
    keys = [
      {
        id: 4, label: "Back office PC", created_at: "2026-12-01T15:00:00",
        last_used_at: "2026-12-15T20:30:00", revoked: false,
      },
      {
        id: 3, label: "", created_at: "2026-11-01T15:00:00",
        last_used_at: null, revoked: true,
      },
    ];
    state = {
      data: {
        sessions: [
          session("here", { is_current: true }),
          session("phone", {
            user_agent: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Safari/604.1",
            ip_address: "198.51.100.4",
          }),
        ],
      },
      isLoading: false, isError: false,
    };
  });

  it("lists each device on the shared table, the current one marked", () => {
    renderPage();
    const [devices] = screen.getAllByRole("table");
    expect(within(devices).getAllByRole("columnheader").map((h) => h.textContent))
      .toEqual(["Device", "Last activity", "Signed in", "IP", ""]);
    const here = screen.getByText("This device").closest("tr")!;
    expect(within(here).getByText("Chrome on macOS")).toBeInTheDocument();
    expect(within(here).getByText("Current")).toBeInTheDocument();
    expect(within(here).queryByRole("button", { name: "Sign out" })).not.toBeInTheDocument();
    const phone = screen.getByText("Safari on iPhone").closest("tr")!;
    expect(within(phone).getByText("198.51.100.4")).toBeInTheDocument();
  });

  it("signs out another device", async () => {
    revokeSession.mockResolvedValue({ revoked: 1 });
    renderPage();
    const phone = screen.getByText("Safari on iPhone").closest("tr")!;
    await userEvent.click(within(phone).getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(revokeSession).toHaveBeenCalledWith("phone"));
    expect(await screen.findByText("Session signed out.")).toBeInTheDocument();
  });

  it("shows a refused sign out", async () => {
    revokeSession.mockRejectedValue(new ApiError(403, "Not your session", null));
    renderPage();
    const phone = screen.getByText("Safari on iPhone").closest("tr")!;
    await userEvent.click(within(phone).getByRole("button", { name: "Sign out" }));
    expect(await screen.findByText("Not your session")).toBeInTheDocument();
  });

  it("asks before signing out every other device", async () => {
    revokeOtherSessions.mockResolvedValue({ revoked: 1 });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Sign out everywhere else" }));
    expect(revokeOtherSessions).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Sign out everywhere else" }));
    await waitFor(() => expect(revokeOtherSessions).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Signed out 1 other session.")).toBeInTheDocument();
  });

  it("shows the load error with a retry", async () => {
    state = { isLoading: false, isError: true, error: new ApiError(500, "Boom", null) };
    renderPage();
    expect(screen.getByText(/Couldn't load sessions/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(refetch).toHaveBeenCalled();
  });

  it("connects a store computer with a code to type or scan", async () => {
    createAgentPairing.mockResolvedValue({
      code: "ABCD-EFGH", expires_at: "2026-12-16T20:10:00", minutes: 10,
      store_name: "Main St",
    });
    renderPage();
    expect(screen.getByRole("heading", { name: "Register computers" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Connect a computer" }));
    expect(createAgentPairing).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("ABCD-EFGH")).toBeInTheDocument();
    // Someone with several stores sees which one it is for.
    expect(screen.getByText("For Main St")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Barcode for connect code ABCD-EFGH" }))
      .toBeInTheDocument();
    expect(screen.getByText(
      "Type or scan this code in DineroBook Manager on the store computer.",
    )).toBeInTheDocument();
    expect(screen.getByText(/This code works once, until/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Make a new code" })).toBeInTheDocument();
  });

  it("lists the connected computers and revokes one after asking", async () => {
    revokeAgentKey.mockResolvedValue({ keys: [] });
    renderPage();
    const pc = screen.getByText("Back office PC").closest("tr")!;
    expect(within(pc).getByText("Active")).toBeInTheDocument();
    const old = screen.getByText("No name").closest("tr")!;
    expect(within(old).getByText("Never")).toBeInTheDocument();
    expect(within(old).getByText("Revoked")).toBeInTheDocument();
    expect(within(old).queryByRole("button")).not.toBeInTheDocument();

    await userEvent.click(within(pc).getByRole("button", { name: "Revoke this computer" }));
    expect(revokeAgentKey).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent('"Back office PC" stops sending');
    await userEvent.click(within(dialog).getByRole("button", { name: "Revoke this computer" }));
    await waitFor(() => expect(revokeAgentKey).toHaveBeenCalledWith(4));
    expect(await screen.findByText("Computer revoked.")).toBeInTheDocument();
  });

  it("hides the computers from someone without the box", () => {
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee", permissions: ["day_close.read"],
    });
    renderPage();
    expect(screen.queryByText("Register computers")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Connect a computer" })).not.toBeInTheDocument();
  });

  it("hides the computers when no store is picked", () => {
    setCurrentIdentity({ ...TEST_ADMIN, role: "superadmin", store_id: null });
    renderPage();
    expect(screen.queryByText("Register computers")).not.toBeInTheDocument();
  });

  // The one code that opens Advanced settings in DineroBook Manager on
  // every store computer (owner, 2026-12-27).
  const SUPERADMIN = {
    ...TEST_ADMIN, role: "superadmin", store_id: null,
    permissions: ["sa_advanced_code.read", "sa_advanced_code.update"],
  };

  it("shows the superadmin the Advanced settings code only when asked, and hides it again", async () => {
    setCurrentIdentity(SUPERADMIN);
    getAdvancedCode.mockResolvedValue({ code: "K7M4-Q2XP" });
    renderPage();
    expect(screen.getByRole("heading", { name: /Advanced settings code/ })).toBeInTheDocument();
    expect(getAdvancedCode).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Show the code" }));
    expect(await screen.findByText("K7M4-Q2XP")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Barcode for the Advanced settings code K7M4-Q2XP" }))
      .toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Hide the code" }));
    expect(screen.queryByText("K7M4-Q2XP")).not.toBeInTheDocument();
  });

  it("asks before it makes a new code", async () => {
    setCurrentIdentity(SUPERADMIN);
    renewAdvancedCode.mockResolvedValue({ code: "NEW2-CD34" });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Make a new code" }));
    expect(renewAdvancedCode).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("stops working on every store computer at once");
    await userEvent.click(within(dialog).getByRole("button", { name: "Make a new code" }));
    expect(await screen.findByText("NEW2-CD34")).toBeInTheDocument();
    expect(renewAdvancedCode).toHaveBeenCalledTimes(1);
  });

  it("takes the old code away when the answer about a new one is lost", async () => {
    setCurrentIdentity(SUPERADMIN);
    getAdvancedCode.mockResolvedValue({ code: "OLD1-AB23" });
    renewAdvancedCode.mockRejectedValue(new Error("down"));
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Show the code" }));
    expect(await screen.findByText("OLD1-AB23")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Make a new code" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Make a new code" }));
    expect(await screen.findByText(/Could not make a new code/)).toBeInTheDocument();
    expect(screen.queryByText("OLD1-AB23")).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show the code" })).toBeEnabled();
  });

  it("says so when the code cannot be shown", async () => {
    setCurrentIdentity(SUPERADMIN);
    getAdvancedCode.mockRejectedValue(new Error("down"));
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Show the code" }));
    expect(await screen.findByText(/Could not show the code/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show the code" })).toBeEnabled();
  });

  it("gives staff with only View no new code, and a store login nothing", () => {
    setCurrentIdentity({ ...SUPERADMIN, role: "staff", permissions: ["sa_advanced_code.read"] });
    const page = renderPage();
    expect(screen.getByRole("button", { name: "Show the code" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Make a new code" })).not.toBeInTheDocument();
    page.unmount();
    setCurrentIdentity(TEST_ADMIN);
    renderPage();
    expect(screen.queryByText("Advanced settings code")).not.toBeInTheDocument();
  });
});
