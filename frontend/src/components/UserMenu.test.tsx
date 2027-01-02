import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { setLanguage } from "../i18n";
import { setCurrentIdentity } from "../lib/auth";
import { NEWEST } from "../lib/whatsNew";
import { englishLeftovers } from "../test/i18n";
import { renderRoute } from "../test/renderRoute";
import { UserMenu } from "./UserMenu";

// The avatar menu and its What's new list (UI-STANDARDS §12).

const answer: { profile: object; status: object } = { profile: {}, status: {} };
const updateProfile = vi.fn();
vi.mock("../api/account", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/account")>();
  const { useQuery } = await import("@tanstack/react-query");
  return {
    ...real,
    useProfile: () => useQuery({ queryKey: ["account", "profile"], queryFn: () => answer.profile }),
    useSessionStatus: () => useQuery({ queryKey: ["status"], queryFn: () => answer.status }),
    updateProfile: (...a: unknown[]) => updateProfile(...a),
  };
});

const ana = {
  user_id: 7, username: "ana", role: "employee", store_id: 1,
  permissions: ["dashboard.read"],
};

function show() {
  return renderRoute(<UserMenu identity={ana as never} onSignOut={() => {}} />);
}

beforeEach(() => {
  setCurrentIdentity(ana as never);
  updateProfile.mockReset().mockResolvedValue({});
  answer.profile = { whats_new_seen: 0, created_at: "2026-10-08T00:00:00" };
  answer.status = { features: ["module_money_services"], impersonation: null };
});
afterEach(() => setLanguage("en"));

it("marks the avatar, and opening the list reads it for this person", async () => {
  show();
  expect(await screen.findByTestId("news-dot")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", {
    name: "User menu for ana. There is news in What's new",
  }));
  await userEvent.click(screen.getByRole("menuitem", { name: /What's new/ }));
  const list = await screen.findByRole("dialog", { name: "What's new" });
  expect(within(list).getByText("A simpler Dashboard, with charts")).toBeInTheDocument();
  // Nothing about work this person may not do.
  expect(within(list).queryByText(/ACH/)).toBeNull();
  // The marks stay while it is read; the avatar's is gone.
  expect(within(list).getAllByText("New")).toHaveLength(2);
  expect(updateProfile).toHaveBeenCalledExactlyOnceWith({ whats_new_seen: NEWEST });
  await waitFor(() => expect(screen.queryByTestId("news-dot")).toBeNull());
  // Its link closes the list.
  await userEvent.click(within(list).getByRole("link", { name: /simpler Dashboard/ }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

it("a list already read has no mark and saves nothing", async () => {
  answer.profile = { whats_new_seen: NEWEST, created_at: "2026-10-08T00:00:00" };
  show();
  await userEvent.click(await screen.findByRole("button", { name: "User menu for ana" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "What's new" }));
  const list = await screen.findByRole("dialog");
  expect(await within(list).findByText("A simpler Dashboard, with charts")).toBeInTheDocument();
  expect(within(list).queryByText("New")).toBeNull();
  expect(screen.queryByTestId("news-dot")).toBeNull();
  expect(updateProfile).not.toHaveBeenCalled();
});

it("signed in as somebody: their news stays unread", async () => {
  answer.status = { features: [], impersonation: { by_user_id: 1, by_name: "x" } };
  show();
  await userEvent.click(await screen.findByRole("button", { name: "User menu for ana" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "What's new" }));
  expect(await screen.findByRole("dialog")).toBeInTheDocument();
  expect(updateProfile).not.toHaveBeenCalled();
});

it("a save that fails leaves the list open and readable", async () => {
  updateProfile.mockRejectedValue(new Error("offline"));
  show();
  await screen.findByTestId("news-dot");
  await userEvent.click(screen.getByRole("button", { name: /User menu/ }));
  await userEvent.click(screen.getByRole("menuitem", { name: /What's new/ }));
  expect(await screen.findByText("A simpler Dashboard, with charts")).toBeInTheDocument();
});

it("is all in Spanish", async () => {
  setLanguage("es");
  show();
  await screen.findByTestId("news-dot");
  await userEvent.click(screen.getByRole("button", { name: /Menú de usuario de ana/ }));
  expect(screen.getByText("Configuración")).toBeInTheDocument();
  expect(screen.getByText("Cerrar sesión")).toBeInTheDocument();
  expect(englishLeftovers(document.body, ["whatsNew.", "shell."])).toEqual([]);
  await userEvent.click(screen.getByRole("menuitem", { name: /Novedades/ }));
  expect(await screen.findByText("Un Panel más sencillo, con gráficas")).toBeInTheDocument();
  expect(englishLeftovers(document.body, ["whatsNew.", "shell.", "common."])).toEqual([]);
});
