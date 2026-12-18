import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminAuditLog from "./SuperadminAuditLog";
import { renderRoute, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Platform audit log: superadmin only; action search, page and rows
// per page reach the query; rows render through the shared table.

const useSuperadminAuditLog = vi.fn();
vi.mock("../api/superadmin", async (orig) => ({
  ...(await orig<typeof import("../api/superadmin")>()),
  useSuperadminAuditLog: (...a: unknown[]) => useSuperadminAuditLog(...a),
}));

function ok() {
  return {
    data: {
      rows: [{
        id: 1, created_at: "2026-10-08T14:00:00", admin_name: "Platform Admin",
        action: "extend_trial", target_type: "store", target_id: "7",
        target_name: "Corner Mart", target_store_id: 7, details: "+14 days",
      }, {
        id: 2, created_at: "2026-10-08T13:00:00", admin_name: "Sara Staff",
        action: "disable_user", target_type: "user", target_id: "12",
        target_name: "maria", target_store_id: 7, details: "User maria",
      }, {
        id: 3, created_at: "2026-10-08T12:00:00", admin_name: "Platform Admin",
        action: "staff_role_deleted", target_type: "staff_role", target_id: "4",
        target_name: "", target_store_id: null, details: "Billing",
      }],
      total: 80, page: 1, total_pages: 2,
    },
    isLoading: false, isError: false, error: null, refetch: vi.fn(),
  };
}

describe("Superadmin audit log", () => {
  afterEach(() => setLanguage("en"));

  beforeEach(() => {
    useSuperadminAuditLog.mockReset();
    useSuperadminAuditLog.mockReturnValue(ok());
    window.localStorage.removeItem("db.page_size.superadmin-audit-log");
  });

  it("is closed to anyone but the superadmin", () => {
    renderRoute(<SuperadminAuditLog />);
    expect(screen.getByText("Superadmin scope required.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("lists entries and pages through them", async () => {
    signInAs({ role: "superadmin", store_id: null });
    const user = userEvent.setup();
    renderRoute(<SuperadminAuditLog />);
    expect(screen.getAllByText("Platform Admin")).toHaveLength(2);
    expect(screen.getByText("+14 days")).toBeInTheDocument();
    expect(screen.getByText("Showing 1–3 of 80")).toBeInTheDocument();
    expect(useSuperadminAuditLog.mock.lastCall).toEqual([1, "", 50, []]);
    await user.click(screen.getByRole("button", { name: /Next/ }));
    await waitFor(() => expect(useSuperadminAuditLog.mock.lastCall).toEqual([2, "", 50, []]));
    await user.selectOptions(screen.getByLabelText("Rows per page"), "100");
    await waitFor(() => expect(useSuperadminAuditLog.mock.lastCall).toEqual([1, "", 100, []]));
  });

  it("reads every action and target in plain words, the target by name and linked", () => {
    signInAs({ role: "superadmin", store_id: null });
    renderRoute(<SuperadminAuditLog />);
    expect(screen.getByText("Trial extended")).toBeInTheDocument();
    expect(screen.getByText("Login switched off")).toBeInTheDocument();
    expect(screen.getByText("Team role deleted")).toBeInTheDocument();
    for (const slug of ["extend_trial", "disable_user", "staff_role_deleted"]) {
      expect(screen.queryByText(slug)).not.toBeInTheDocument();
    }
    expect(screen.getByText("Login")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Corner Mart" }))
      .toHaveAttribute("href", "/superadmin/stores/7/drill");
    expect(screen.getByRole("link", { name: "maria" }))
      .toHaveAttribute("href", "/superadmin/users?q=maria");
    // A role that no longer exists reads by its number and links to
    // nothing it could not open.
    expect(screen.getByRole("link", { name: "#4" }))
      .toHaveAttribute("href", "/superadmin/staff/roles/4");
  });

  it("searches as you type, sending the actions whose words match", async () => {
    signInAs({ role: "superadmin", store_id: null });
    const user = userEvent.setup();
    renderRoute(<SuperadminAuditLog />);
    await user.type(screen.getByLabelText("Search who, what, or details…"), "switched off");
    await waitFor(() => expect(useSuperadminAuditLog.mock.lastCall?.[1]).toBe("switched off"));
    const actions = useSuperadminAuditLog.mock.lastCall?.[3] as string[];
    expect(actions).toEqual(expect.arrayContaining(["disable_user", "disable_store"]));
    expect(actions).not.toContain("extend_trial");
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    signInAs({ role: "superadmin", store_id: null });
    renderRoute(<SuperadminAuditLog />);
    expect(screen.getByText("Prueba extendida")).toBeInTheDocument();
    expect(screen.getByText("Acceso desactivado")).toBeInTheDocument();
    expect(screen.getByText("Acceso")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["audit.", "saAudit."])).toEqual([]);
  });
});
