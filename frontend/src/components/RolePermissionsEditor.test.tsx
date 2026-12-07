import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { RolePermissionsEditor } from "./RolePermissionsEditor";
import { callsTo, mockFetch, type MockHandler } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";

// The one role-permissions editor behind the superadmin store page.
// A privilege-escalation surface (Auth INVARIANTS): pinned here are
// what is sent (only changed, editable roles — a role sent to a
// store endpoint becomes that store's override), what is locked or
// hidden, that a reset always asks first, and that only the store
// Admin's boxes are offered (owner, 2026-12-06).

const URL = "/api/v2/superadmin/stores/7/permissions";
const row = (on: Partial<Record<string, boolean>> = {}) => ({
  create: false, read: false, update: false, delete: false, ...on,
});
const ALL = row({ create: true, read: true, update: true, delete: true });
function grid(over: { editable?: string[]; overrides?: string[] } = {}) {
  return {
    roles: ["admin", "employee", "support"],
    editable_roles: over.editable ?? ["admin", "employee"],
    has_overrides: over.overrides ?? [],
    resources: ["transfers"],
    actions: ["create", "read", "update", "delete"],
    matrix: {
      // The Admin row is the store Admin's boxes.
      admin: { transfers: ALL },
      employee: { transfers: row({ read: true }) },
      support: { transfers: row() },
    },
  };
}
// The same store with Retail off: the Admin holds no Lottery, while
// the Employee row still carries a box given before.
function gridWithLotteryOff() {
  return {
    roles: ["admin", "employee"],
    editable_roles: ["employee"],
    has_overrides: [],
    resources: ["transfers", "lottery"],
    actions: ["create", "read", "update", "delete"],
    matrix: {
      admin: { transfers: ALL, lottery: row() },
      employee: { transfers: row({ read: true }), lottery: row({ read: true }) },
    },
  };
}

function render(handlers: Record<string, MockHandler>, props: { hideLockedRoles?: boolean } = {}) {
  const calls = mockFetch(handlers);
  renderRoute(<RolePermissionsEditor endpoint={URL} queryKey={["t", 7]} {...props} />);
  return calls;
}

beforeEach(() => { signInAs({ role: "superadmin", store_id: null, permissions: [] }); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("RolePermissionsEditor", () => {
  it("sends only the role that changed, never an untouched editable one", async () => {
    const calls = render({
      [`GET ${URL}`]: { body: grid() },
      [`PUT ${URL}`]: { body: grid({ overrides: ["employee"] }) },
    });
    await userEvent.click(await screen.findByLabelText("Create — Money transfers (employee)"));
    await userEvent.click(screen.getByLabelText("Edit — Money transfers (employee)"));
    await userEvent.click(screen.getByRole("button", { name: "Save permissions" }));
    expect(await screen.findByText("2 permissions updated.")).toBeInTheDocument();
    expect(callsTo(calls, `PUT ${URL}`)[0].body).toEqual({
      matrix: { employee: { transfers: row({ read: true, create: true, update: true }) } },
    });
  });

  it("locks a role the caller cannot change", async () => {
    render({ [`GET ${URL}`]: { body: grid() } });
    const box = await screen.findByLabelText("Create — Money transfers (support)");
    expect(box).toBeDisabled();
    expect(screen.getByText("View only")).toBeInTheDocument();
  });

  it("leaves locked roles out with hideLockedRoles", async () => {
    render({ [`GET ${URL}`]: { body: grid() } }, { hideLockedRoles: true });
    expect(await screen.findByLabelText("Create — Money transfers (admin)")).toBeEnabled();
    expect(screen.queryByLabelText("Create — Money transfers (support)")).not.toBeInTheDocument();
  });

  it("ticks every action of a resource from the All column", async () => {
    const calls = render({
      [`GET ${URL}`]: { body: grid() },
      [`PUT ${URL}`]: { body: grid() },
    });
    await userEvent.click(await screen.findByLabelText("All actions — transfers (employee)"));
    for (const a of ["Create", "View", "Edit", "Delete"]) {
      expect(screen.getByLabelText(`${a} — Money transfers (employee)`)).toBeChecked();
    }
    await userEvent.click(screen.getByRole("button", { name: "Save permissions" }));
    await screen.findByText("3 permissions updated.");
    expect(callsTo(calls, `PUT ${URL}`)[0].body).toEqual({
      matrix: { employee: { transfers: ALL } },
    });
  });

  it("offers only the boxes the store's Admin holds, on every role", async () => {
    render({ [`GET ${URL}`]: { body: gridWithLotteryOff() } });
    await screen.findByLabelText("Delete — Money transfers (employee)");
    expect(screen.queryByLabelText("View — Lottery (employee)")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("View — Lottery (admin)")).not.toBeInTheDocument();
  });

  it("keeps a box the role already had when it saves", async () => {
    const calls = render({
      [`GET ${URL}`]: { body: gridWithLotteryOff() },
      [`PUT ${URL}`]: { body: gridWithLotteryOff() },
    });
    await userEvent.click(await screen.findByLabelText("Create — Money transfers (employee)"));
    await userEvent.click(screen.getByRole("button", { name: "Save permissions" }));
    await screen.findByText("1 permission updated.");
    expect(callsTo(calls, `PUT ${URL}`)[0].body).toEqual({
      matrix: {
        employee: {
          transfers: row({ read: true, create: true }),
          lottery: row({ read: true }),
        },
      },
    });
  });

  it("confirms a reset before posting it", async () => {
    const calls = render({
      [`GET ${URL}`]: { body: grid({ overrides: ["employee"] }) },
      [`POST ${URL}/reset`]: { body: grid() },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Reset to defaults" }));
    const dialog = await screen.findByRole("dialog", { name: "Reset employee permissions?" });
    expect(callsTo(calls, `POST ${URL}/reset`)).toHaveLength(0);
    await userEvent.click(within(dialog).getByRole("button", { name: "Reset to defaults" }));
    expect(await screen.findByText("Employee permissions reset to the defaults.")).toBeInTheDocument();
    expect(callsTo(calls, `POST ${URL}/reset`)[0].body).toEqual({ role: "employee" });
  });

  it("Discard changes drops the unsaved toggles", async () => {
    render({ [`GET ${URL}`]: { body: grid() } });
    const box = await screen.findByLabelText("Create — Money transfers (employee)");
    await userEvent.click(box);
    expect(box).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Discard changes" }));
    expect(screen.getByLabelText("Create — Money transfers (employee)")).not.toBeChecked();
  });

  it("shows a refused save and keeps the edit", async () => {
    render({
      [`GET ${URL}`]: { body: grid() },
      [`PUT ${URL}`]: { status: 403, body: { detail: "Only the store Admin's permissions can be given." } },
    });
    await userEvent.click(await screen.findByLabelText("Create — Money transfers (employee)"));
    await userEvent.click(screen.getByRole("button", { name: "Save permissions" }));
    expect(await screen.findByText("Only the store Admin's permissions can be given.")).toBeInTheDocument();
    expect(screen.getByLabelText("Create — Money transfers (employee)")).toBeChecked();
  });

  it("shows a load error with a retry", async () => {
    let fail = true;
    render({
      [`GET ${URL}`]: () => (fail
        ? { status: 500, body: { detail: "Down." } }
        : { body: grid() }),
    });
    expect(await screen.findByText("Down.")).toBeInTheDocument();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: /retry|try again/i }));
    expect(await screen.findByLabelText("Create — Money transfers (admin)")).toBeInTheDocument();
  });
});
