import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import AccountNotifications from "./AccountNotifications";
import { ApiError } from "../lib/api";
import { renderRouteWithGuard } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { tipText } from "../test/tips";

// Account → Notifications (per-person email / push switches). It had
// no tests. Pinned: the switches load from the server, an edit shows
// Unsaved changes and holds a navigation away, Save sends the draft
// and clears the bar, a refused save keeps both, and a failed load
// offers Retry instead of a form of defaults.

const useNotifications = vi.fn();
const updateNotifications = vi.fn();

vi.mock("../api/account", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/account")>();
  return {
    ...real,
    useNotifications: () => useNotifications(),
    updateNotifications: (...a: unknown[]) => updateNotifications(...a),
    usePushStatus: () => ({ data: undefined, isLoading: false }),
  };
});
vi.mock("../lib/push", () => ({
  getPushPermission: () => "default",
  hasLocalSubscription: () => Promise.resolve(false),
  pushSupported: () => false,
  subscribeBrowser: vi.fn(),
  unsubscribeBrowser: vi.fn(),
}));

const PREFS = {
  notify_trial_reminders: true, notify_announcement_email: false,
  notify_locked_day_digest: true, notify_daily_summary: true,
  notify_trial_reminders_push: false, notify_announcement_push: true,
  notify_locked_day_digest_push: false, notify_daily_summary_push: false,
  notify_ticket_updates: true, notify_ticket_updates_push: false,
  notify_new_sign_in: true, notify_new_sign_in_push: true,
  ticket_updates_applies: true, trial_toggle_applies: true,
  locked_day_digest_applies: true, daily_summary_applies: true,
  role: "admin",
};

const refetch = vi.fn();
beforeEach(() => {
  refetch.mockReset();
  useNotifications.mockReturnValue({
    data: PREFS, isLoading: false, isError: false, error: null, refetch,
  });
  updateNotifications.mockReset().mockResolvedValue(PREFS);
});

const announcementEmail = () =>
  screen.getByRole("switch", { name: "Email — Platform announcements" });

function renderPage() {
  return renderRouteWithGuard(<AccountNotifications />, { path: "/account/notifications" });
}

describe("AccountNotifications", () => {
  it("loads each switch from the server, clean", () => {
    renderPage();
    expect(announcementEmail()).not.toBeChecked();
    expect(screen.getByRole("switch", { name: "Push — Platform announcements" })).toBeChecked();
    expect(screen.queryByText("Unsaved changes")).toBeNull();
  });

  it("an edit shows Unsaved changes and holds a navigation away", async () => {
    const { router } = renderPage();
    await userEvent.click(announcementEmail());
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    act(() => { void router.navigate("/dashboard"); });
    expect(await screen.findByText(
      "You have unsaved notification preferences. Leave without saving?",
    )).toBeInTheDocument();
  });

  it("Save sends the switches and clears the bar", async () => {
    renderPage();
    await userEvent.click(announcementEmail());
    await userEvent.click(screen.getByRole("button", { name: "Save preferences" }));
    await waitFor(() => expect(updateNotifications).toHaveBeenCalledWith(
      expect.objectContaining({ notify_announcement_email: true }),
    ));
    expect(await screen.findByText("Notification preferences saved.")).toBeInTheDocument();
    expect(screen.queryByText("Unsaved changes")).toBeNull();
  });

  it("a refused save shows why and keeps the edit", async () => {
    updateNotifications.mockRejectedValue(new ApiError(400, "Push is off for this store.", null));
    renderPage();
    await userEvent.click(announcementEmail());
    await userEvent.click(screen.getByRole("button", { name: "Save preferences" }));
    expect(await screen.findByText("Push is off for this store.")).toBeInTheDocument();
    expect(announcementEmail()).toBeChecked();
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
  });

  it("the new sign-in alert loads from the server and saves when switched off", async () => {
    renderPage();
    const email = screen.getByRole("switch", { name: "Email — New sign-in alert" });
    const push = screen.getByRole("switch", { name: "Push — New sign-in alert" });
    expect(email).toBeChecked();
    expect(push).toBeChecked();
    await userEvent.click(email);
    await userEvent.click(screen.getByRole("button", { name: "Save preferences" }));
    await waitFor(() => expect(updateNotifications).toHaveBeenCalledWith(
      expect.objectContaining({ notify_new_sign_in: false, notify_new_sign_in_push: true }),
    ));
  });

  it("an alert never switched on shows off and can be switched on", async () => {
    useNotifications.mockReturnValue({
      data: { ...PREFS, notify_new_sign_in: false, notify_new_sign_in_push: false },
      isLoading: false, isError: false, error: null, refetch,
    });
    renderPage();
    const email = screen.getByRole("switch", { name: "Email — New sign-in alert" });
    expect(email).not.toBeChecked();
    expect(email).toBeEnabled();
    await userEvent.click(email);
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
  });

  it("a failed load offers Retry, not a form of defaults", async () => {
    useNotifications.mockReturnValue({
      data: undefined, isLoading: false, isError: true,
      error: new ApiError(500, "down", null), refetch,
    });
    renderPage();
    expect(screen.queryByRole("button", { name: "Save preferences" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  // Redesign after the PaceUI study (owner, 2026-12-09).
  it("groups the alerts under Your account and Your store, each with Email and Push", () => {
    renderPage();
    const account = screen.getByRole("region", { name: "Your account" });
    expect(within(account).getByText("New sign-in alert")).toBeInTheDocument();
    expect(within(account).getByText("Support-ticket updates")).toBeInTheDocument();
    expect(within(account).getByText("Platform announcements")).toBeInTheDocument();
    const store = screen.getByRole("region", { name: "Your store" });
    for (const title of [
      "Daily book close-out digest", "Daily summary", "Trial-ending reminder",
    ]) {
      expect(within(store).getByText(title)).toBeInTheDocument();
      expect(within(store).getByRole("switch", { name: `Email — ${title}` })).toBeInTheDocument();
      expect(within(store).getByRole("switch", { name: `Push — ${title}` })).toBeInTheDocument();
    }
    // Two alerts nothing ever sent were removed (owner, 2026-12-11).
    expect(screen.queryByText("High over/short alert")).toBeNull();
    expect(screen.queryByText("Store inactivity alert")).toBeNull();
    // The old reference table is gone; what is always sent is a short list.
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText(/A password reset email/)).toBeInTheDocument();
  });

  it("leaves out an alert that cannot reach this person", () => {
    useNotifications.mockReturnValue({
      data: {
        ...PREFS, trial_toggle_applies: false, locked_day_digest_applies: false,
        daily_summary_applies: false,
      },
      isLoading: false, isError: false, error: null, refetch,
    });
    renderPage();
    expect(screen.queryByText("Trial-ending reminder")).toBeNull();
    expect(screen.queryByText("Daily summary")).toBeNull();
    // No store alert left: no empty "Your store" group either.
    expect(screen.queryByRole("region", { name: "Your store" })).toBeNull();
    expect(screen.getByRole("region", { name: "Your account" })).toBeInTheDocument();
  });

  it("says when an alert is sent behind its (i)", () => {
    renderPage();
    expect(screen.queryByText(/Quiet days send nothing/)).toBeNull();
    expect(tipText(screen.getByText("Daily summary"))).toMatch(/Quiet days send nothing/);
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    try {
      renderPage();
      expect(screen.getByText("Su cuenta")).toBeInTheDocument();
      expect(screen.getByText("Siempre se envían")).toBeInTheDocument();
      expect(englishLeftovers(document.body, ["notify."])).toEqual([]);
    } finally {
      setLanguage("en");
    }
  });
});
