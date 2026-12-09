import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import JoinStore from "./JoinStore";
import MyInvites from "./MyInvites";
import { InviteModal } from "../components/InviteModal";
import { StoreInvites } from "../components/StoreInvites";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { BELL_ITEMS } from "../lib/bellItems";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { TEST_ADMIN } from "../test/setup";

// Store invites (owner, 2026-12-04 / 2026-12-08). Pinned: the store's
// Invite popup checks the email and the role before calling, sends
// email + role, and puts a refused email under its box; the person's
// Invites page accepts / declines and offers to open the store; the
// sign-up link makes a login with the invite's email, sends an email
// that has a login to sign in instead, and says why a used link does
// not work; the bell row has no dismiss; every screen in Spanish.

const api = vi.hoisted(() => ({
  sendInvite: vi.fn(),
  cancelInvite: vi.fn(),
  changeMemberRole: vi.fn(),
  removeMember: vi.fn(),
  acceptInvite: vi.fn(),
  acceptInviteLink: vi.fn(),
  switchStore: vi.fn(),
  declineInvite: vi.fn(),
  lookUpInvite: vi.fn(),
  joinWithInvite: vi.fn(),
  myInvites: vi.fn(),
  storeInvites: vi.fn(),
  storeMembers: vi.fn(),
}));

vi.mock("../api/invites", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/invites")>()),
  sendInvite: (...a: unknown[]) => api.sendInvite(...a),
  cancelInvite: (...a: unknown[]) => api.cancelInvite(...a),
  changeMemberRole: (...a: unknown[]) => api.changeMemberRole(...a),
  removeMember: (...a: unknown[]) => api.removeMember(...a),
  acceptInvite: (...a: unknown[]) => api.acceptInvite(...a),
  acceptInviteLink: (...a: unknown[]) => api.acceptInviteLink(...a),
  declineInvite: (...a: unknown[]) => api.declineInvite(...a),
  lookUpInvite: (...a: unknown[]) => api.lookUpInvite(...a),
  joinWithInvite: (...a: unknown[]) => api.joinWithInvite(...a),
  useMyInvites: () => api.myInvites(),
  useStoreInvites: () => api.storeInvites(),
  useStoreMembers: () => api.storeMembers(),
}));

vi.mock("../api/switchStore", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/switchStore")>()),
  switchStore: (...a: unknown[]) => api.switchStore(...a),
}));

vi.mock("../api/roles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/roles")>()),
  useAccessRoles: () => ({
    data: { roles: [{ id: 7, name: "Cashier" }], admin_grants: [] },
  }),
}));

vi.mock("../api/admin", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/admin")>()),
  useAdminUsers: () => ({ data: { rows: [], assignable_roles: ["admin", "employee"] } }),
}));

const MY_INVITE = {
  id: 3, store_name: "Tienda Sol", role: "employee", role_name: "Cashier",
  invited_by_name: "Rosa", expires_at: "2026-12-15T10:00:00",
};

const LOOKUP = {
  status: "pending", store_name: "Tienda Sol", role: "employee",
  role_name: "Cashier", email: "new@x.com", has_login: false,
  // No employee record named: nothing to start the form from.
  full_name: "", phone: "", address_line1: "", address_line2: "",
  city: "", state: "", zip_code: "",
};

function wrap(node: ReactNode, url = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[url]}>
          <Routes>
            <Route path="/" element={node} />
            <Route path="/join" element={node} />
            <Route path="/login" element={<p>login page</p>} />
            <Route path="/home" element={<p>home page</p>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

const onClose = vi.fn();

beforeEach(() => {
  setLanguage("en");
  setCurrentIdentity(TEST_ADMIN);
  Object.values(api).forEach((f) => f.mockReset());
  onClose.mockReset();
  api.sendInvite.mockResolvedValue({ email: "bob@b.com" });
  api.acceptInvite.mockResolvedValue({ store_id: 9, store_name: "Tienda Sol" });
  api.declineInvite.mockResolvedValue(undefined);
  api.lookUpInvite.mockResolvedValue(LOOKUP);
  api.joinWithInvite.mockResolvedValue({
    access_token: "x", token_type: "Bearer", expires_in: 1800, user_id: 5,
    username: "new@x.com", full_name: "New", role: "employee", store_id: 2,
    permissions: [],
  });
  api.myInvites.mockReturnValue({
    data: { rows: [MY_INVITE] }, isLoading: false, isError: false,
    error: null, refetch: vi.fn(),
  });
  api.storeInvites.mockReturnValue({
    data: {
      rows: [{
        id: 1, email: "wait@x.com", role: "employee", store_role_id: 7,
        role_name: "Cashier", invited_by_name: "Rosa",
        created_at: "2026-12-08T10:00:00", expires_at: "2026-12-15T10:00:00",
        status: "pending",
      }],
    },
  });
  api.storeMembers.mockReturnValue({
    data: {
      rows: [{
        user_id: 4, name: "Bob", email: "bob@b.com", role: "employee",
        store_role_id: 7, role_name: "Cashier", added_at: "2026-12-08T10:00:00",
        can_manage: true, is_last_admin: false,
      }],
    },
  });
});

describe("Invite popup", () => {
  it("checks the email and the role before calling", async () => {
    const user = userEvent.setup();
    wrap(<InviteModal onClose={onClose} />);
    await user.click(screen.getByRole("button", { name: "Send invite" }));
    expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getAllByText("Choose a role").length).toBeGreaterThan(0);
    expect(api.sendInvite).not.toHaveBeenCalled();
  });

  it("sends the email and the picked role and closes", async () => {
    const user = userEvent.setup();
    wrap(<InviteModal onClose={onClose} />);
    await user.type(screen.getByLabelText(/^Email/), " bob@b.com ");
    await user.selectOptions(screen.getByLabelText(/^Role/), "saved:7");
    await user.click(screen.getByRole("button", { name: "Send invite" }));
    await waitFor(() => expect(api.sendInvite).toHaveBeenCalledWith({
      email: "bob@b.com", role: "employee", store_role_id: 7,
    }));
    expect(onClose).toHaveBeenCalled();
  });

  it("puts a refused email under its box", async () => {
    api.sendInvite.mockRejectedValue(new ApiError(409, "Already here", {
      detail: {
        message: "This person already works at this store.",
        field_errors: { email: "This person already works at this store." },
      },
    }));
    const user = userEvent.setup();
    wrap(<InviteModal onClose={onClose} />);
    await user.type(screen.getByLabelText(/^Email/), "admin@x.com");
    await user.selectOptions(screen.getByLabelText(/^Role/), "admin");
    await user.click(screen.getByRole("button", { name: "Send invite" }));
    expect(await screen.findByText("This person already works at this store."))
      .toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe("The store's invites and people from other stores", () => {
  it("lists both and cancels an invite after asking", async () => {
    api.cancelInvite.mockResolvedValue(undefined);
    const user = userEvent.setup();
    wrap(<StoreInvites />);
    expect(screen.getByText("wait@x.com")).toBeInTheDocument();
    expect(screen.getByText("From other stores")).toBeInTheDocument();
    expect(screen.getByText("Bob")).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: "Cancel invite" })[0]);
    expect(screen.getByText("Cancel this invite?")).toBeInTheDocument();
    const dialog = screen.getByRole("dialog");
    await user.click(
      [...dialog.querySelectorAll("button")].find((b) => b.textContent === "Cancel invite")!,
    );
    await waitFor(() => expect(api.cancelInvite).toHaveBeenCalledWith(1));
  });

  it("shows nothing when there is nothing", () => {
    api.storeInvites.mockReturnValue({ data: { rows: [] } });
    api.storeMembers.mockReturnValue({ data: { rows: [] } });
    const { container } = wrap(<StoreInvites />);
    expect(container.textContent).toBe("");
  });
});

describe("My invites", () => {
  it("accepts and offers to open the store", async () => {
    const user = userEvent.setup();
    wrap(<MyInvites />);
    expect(screen.getByText("Tienda Sol")).toBeInTheDocument();
    expect(screen.getByText("Cashier")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(api.acceptInvite).toHaveBeenCalledWith(3));
    expect(await screen.findByRole("button", { name: "Open Tienda Sol" })).toBeInTheDocument();
  });

  it("declines", async () => {
    const user = userEvent.setup();
    wrap(<MyInvites />);
    await user.click(screen.getByRole("button", { name: "Decline" }));
    await waitFor(() => expect(api.declineInvite).toHaveBeenCalledWith(3));
  });
});

describe("The sign-up link", () => {
  it("says a link without a token is not valid", () => {
    wrap(<JoinStore />, "/join");
    expect(screen.getByText("This invite can't be used")).toBeInTheDocument();
    expect(api.lookUpInvite).not.toHaveBeenCalled();
  });

  it("makes the login with the invite's email and opens the app", async () => {
    const user = userEvent.setup();
    wrap(<JoinStore />, "/join?token=tok1");
    expect(await screen.findByText("Join Tienda Sol")).toBeInTheDocument();
    expect(screen.getByDisplayValue("new@x.com")).toBeDisabled();
    await user.type(screen.getByLabelText(/^Full name/), "New Person");
    await user.type(screen.getByLabelText(/^Phone/), "5551234567");
    await user.type(screen.getByLabelText(/^Password/), "longpass1");
    await user.type(screen.getByLabelText(/^Confirm password/), "longpass1");
    await user.click(screen.getByRole("button", { name: "Create my login" }));
    await waitFor(() => expect(api.joinWithInvite).toHaveBeenCalledWith(
      expect.objectContaining({
        token: "tok1", full_name: "New Person", phone: "5551234567",
        password: "longpass1", confirm_password: "longpass1",
      }),
    ));
    expect(await screen.findByText("home page")).toBeInTheDocument();
  });

  it("starts from the store's record of the person, who can correct it", async () => {
    api.lookUpInvite.mockResolvedValue({
      ...LOOKUP, full_name: "Rosa Diaz", phone: "3055550133",
      address_line1: "7 Bay St", address_line2: "Apt 2",
      city: "Miami", state: "FL", zip_code: "33101",
    });
    const user = userEvent.setup();
    wrap(<JoinStore />, "/join?token=tok1");
    expect(await screen.findByDisplayValue("Rosa Diaz")).toBeInTheDocument();
    expect(screen.getByDisplayValue("7 Bay St")).toBeInTheDocument();
    const phone = screen.getByLabelText(/^Phone/);
    await user.clear(phone);
    await user.type(phone, "3055550144");
    await user.type(screen.getByLabelText(/^Password/), "longpass1");
    await user.type(screen.getByLabelText(/^Confirm password/), "longpass1");
    await user.click(screen.getByRole("button", { name: "Create my login" }));
    await waitFor(() => expect(api.joinWithInvite).toHaveBeenCalledWith(
      expect.objectContaining({
        full_name: "Rosa Diaz", phone: "3055550144", address: "7 Bay St",
        address_line2: "Apt 2", city: "Miami", state: "FL", zip_code: "33101",
      }),
    ));
  });

  it("catches a password mismatch before calling", async () => {
    const user = userEvent.setup();
    wrap(<JoinStore />, "/join?token=tok1");
    await screen.findByText("Join Tienda Sol");
    await user.type(screen.getByLabelText(/^Full name/), "New Person");
    await user.type(screen.getByLabelText(/^Password/), "longpass1");
    await user.type(screen.getByLabelText(/^Confirm password/), "longpass2");
    await user.click(screen.getByRole("button", { name: "Create my login" }));
    expect(api.joinWithInvite).not.toHaveBeenCalled();
  });

  it("sends an email that has a login to sign in", async () => {
    window.localStorage.clear(); // not signed in on this browser
    api.lookUpInvite.mockResolvedValue({ ...LOOKUP, has_login: true });
    const user = userEvent.setup();
    wrap(<JoinStore />, "/join?token=tok1");
    await user.click(await screen.findByRole("button", { name: "Sign in to accept" }));
    expect(await screen.findByText("login page")).toBeInTheDocument();
  });

  it("accepts with the link once signed in and opens the store", async () => {
    api.lookUpInvite.mockResolvedValue({ ...LOOKUP, has_login: true });
    api.acceptInviteLink.mockResolvedValue({ store_id: 9, store_name: "Tienda Sol" });
    api.switchStore.mockResolvedValue({ role: "employee", permissions: [] });
    const user = userEvent.setup();
    wrap(<JoinStore />, "/join?token=tok1");
    await user.click(await screen.findByRole("button", { name: "Accept the invite" }));
    await waitFor(() => expect(api.acceptInviteLink).toHaveBeenCalledWith("tok1"));
    expect(api.switchStore).toHaveBeenCalledWith(9);
  });

  it("shows why the link did not accept", async () => {
    api.lookUpInvite.mockResolvedValue({ ...LOOKUP, has_login: true });
    api.acceptInviteLink.mockRejectedValue(new ApiError(403, "This invite is for another email.", null));
    const user = userEvent.setup();
    wrap(<JoinStore />, "/join?token=tok1");
    await user.click(await screen.findByRole("button", { name: "Accept the invite" }));
    expect(await screen.findByText("This invite is for another email.")).toBeInTheDocument();
    expect(api.switchStore).not.toHaveBeenCalled();
  });

  it("says why a used or expired link does not work", async () => {
    api.lookUpInvite.mockResolvedValue({ ...LOOKUP, status: "expired" });
    wrap(<JoinStore />, "/join?token=tok1");
    expect(await screen.findByText("This invite has expired. Ask the store for a new one."))
      .toBeInTheDocument();
    expect(screen.queryByLabelText(/^Full name/)).not.toBeInTheDocument();
  });
});

describe("The bell row", () => {
  it("opens the Invites page and has no dismiss", () => {
    const spec = BELL_ITEMS["store_invite.pending"];
    const item = { key: "store_invite.pending", kind: "store_invite.pending" as const, urgency: "due" as const, count: 2 };
    expect(spec.to(item, { storeDay: "2026-12-08" })).toBe("/invites");
    expect(spec.title(item, { storeDay: "2026-12-08" })).toBe("2 stores invited you");
    expect(spec.personal).toBe(true);
  });
});

describe("In Spanish", () => {
  const AREAS = ["invite.", "myInvites.", "join."];

  it("the store's popup and lists", () => {
    setLanguage("es");
    wrap(<><InviteModal onClose={onClose} /><StoreInvites /></>);
    expect(englishLeftovers(document.body, AREAS)).toEqual([]);
  });

  it("the person's invites", () => {
    setLanguage("es");
    wrap(<MyInvites />);
    expect(englishLeftovers(document.body, AREAS)).toEqual([]);
  });

  it("the sign-up link", async () => {
    setLanguage("es");
    wrap(<JoinStore />, "/join?token=tok1");
    await screen.findByText("Únase a Tienda Sol");
    expect(englishLeftovers(document.body, AREAS)).toEqual([]);
  });
});
