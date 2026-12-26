import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import CheckCashingDevices from "./CheckCashingDevices";
import { setLanguage } from "../i18n";
import { chosenCamera } from "../lib/camera";
import { fakeDeskApp, leaveDeskApp, type DeskMsg } from "../test/deskApp";
import { englishLeftovers } from "../test/i18n";
import { renderRoute, signInAs } from "../test/renderRoute";

// Check cashing → Settings → Devices (owner, 2026-12-26: "to check
// connected devices ... like if an external camera or the check cashing
// hardware like the excella stx or maybe another model"): the scanner
// and its model, or what is wrong and what to do; the cameras; the
// app's version and its waiting update.

const api = vi.hoisted(() => ({ useCheckDevice: vi.fn() }));
vi.mock("../api/checkCashing", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/checkCashing")>()),
  ...api,
}));

const CASHIER = ["check_cashing.read", "check_cashing.create"];
const MANAGER = [...CASHIER, "check_cashing_manage.update"];
const STX = {
  ok: true, status: "ready", problem: "", model: "MagTek Excella STX",
  serial: "B1C2D3E", firmware: "1.12",
};
const missing = (problem: string) => ({ ok: true, status: "not_connected", problem });

type Answers = {
  scanner?: Record<string, unknown> | null;
  app?: Record<string, unknown> | null;
  restart?: Record<string, unknown>;
};
/** The Windows app, answering with whatever `now` holds. */
function app(now: Answers) {
  return fakeDeskApp((m: DeskMsg) => {
    if (m.type === "scanner.info") return now.scanner === undefined ? STX : now.scanner;
    if (m.type === "app.info") {
      return now.app === undefined ? { ok: true, version: "1.1.0", update: null } : now.app;
    }
    if (m.type === "app.restart") return now.restart ?? { ok: true };
    return null;
  });
}

function cameras(labels: string[], getUserMedia = vi.fn<(c: MediaStreamConstraints) => Promise<unknown>>(() => Promise.resolve({
  getTracks: () => [{ stop: vi.fn() }],
  getVideoTracks: () => [{ getSettings: () => ({ deviceId: "cam0" }) }],
}))) {
  const on: Record<string, () => void> = {};
  const list = [...labels];
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: {
      getUserMedia,
      enumerateDevices: () => Promise.resolve([
        { kind: "audioinput", deviceId: "mic", label: "Microphone" },
        ...list.map((label, i) => ({ kind: "videoinput", deviceId: `cam${i}`, label })),
      ]),
      addEventListener: (type: string, fn: () => void) => { on[type] = fn; },
      removeEventListener: vi.fn(),
    },
  });
  return { getUserMedia, plugIn: (label: string) => { list.push(label); act(() => on.devicechange()); } };
}

const card = (title: string) =>
  within(screen.getByRole("heading", { name: title }).closest(".ds-card") as HTMLElement);

beforeEach(() => {
  signInAs({ permissions: MANAGER });
  window.localStorage.removeItem("db.check_camera");
  HTMLMediaElement.prototype.play = vi.fn(() => Promise.resolve());
  api.useCheckDevice.mockReturnValue({
    data: { state: "none", name: "", activated_by: "", activated_at: "", last_seen_at: "", next_move_at: "" },
    isLoading: false, isError: false, error: null, isFetching: false, refetch: vi.fn(),
  });
  cameras([]);
});
afterEach(() => {
  leaveDeskApp();
  vi.useRealTimers();
  Object.defineProperty(navigator, "mediaDevices", { value: undefined, configurable: true });
});

describe("the check scanner", () => {
  it("says which scanner is connected, before the computer is activated too", async () => {
    app({});
    renderRoute(<CheckCashingDevices />);
    expect(await screen.findByText("MagTek Excella STX")).toBeInTheDocument();
    const box = card("Check scanner");
    expect(box.getByText("Connected")).toBeInTheDocument();
    expect(box.getByText("B1C2D3E")).toBeInTheDocument();
    expect(box.getByText("1.12")).toBeInTheDocument();
  });

  it("leaves out what the scanner does not tell", async () => {
    app({ scanner: { ...STX, model: "MagTek Excella", serial: "", firmware: "" } });
    renderRoute(<CheckCashingDevices />);
    expect(await screen.findByText("MagTek Excella")).toBeInTheDocument();
    expect(screen.queryByText("Serial number")).not.toBeInTheDocument();
    expect(screen.queryByText("Firmware")).not.toBeInTheDocument();
  });

  it.each([
    ["not_found", /No check scanner was found/, false],
    ["no_answer", /plugged in but does not answer/, false],
    ["looking", /has not answered yet/, false],
    ["no_driver", /driver is not on this computer/, true],
    ["bad_driver", /driver on this computer cannot be used/, true],
    ["something_newer", /No check scanner was found/, false],
  ])("says what to do: %s", async (problem, text, driver) => {
    app({ scanner: missing(problem) });
    renderRoute(<CheckCashingDevices />);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(card("Check scanner").getByText("Not connected")).toBeInTheDocument();
    expect(screen.queryAllByRole("link", { name: "Get the MagTek driver" })).toHaveLength(driver ? 1 : 0);
  });

  it("looks again on the button, and by itself", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const now: Answers = { scanner: missing("not_found") };
    app(now);
    renderRoute(<CheckCashingDevices />);
    await screen.findByText(/No check scanner was found/);
    now.scanner = STX;
    await act(async () => { await vi.advanceTimersByTimeAsync(6_100); });
    expect(screen.getByText("MagTek Excella STX")).toBeInTheDocument();
    now.scanner = missing("no_answer");
    await userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      .click(screen.getByRole("button", { name: "Look again" }));
    expect(await screen.findByText(/does not answer/)).toBeInTheDocument();
  });

  it("tells someone on the first version to get the new one", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    app({ scanner: null, app: null }); // 1.0.0 answers neither question
    renderRoute(<CheckCashingDevices />);
    await act(async () => { await vi.advanceTimersByTimeAsync(8_100); });
    expect(await screen.findByText(/This version of Check Desk cannot show the scanner/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download for Windows" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Check Desk" })).not.toBeInTheDocument();
  });
});

describe("the Windows app", () => {
  it("shows its version and that it updates by itself", async () => {
    app({});
    renderRoute(<CheckCashingDevices />);
    expect(await screen.findByText("1.1.0")).toBeInTheDocument();
    expect(screen.getByText(/New versions download by themselves/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restart to update" })).not.toBeInTheDocument();
  });

  it("restarts into a waiting version", async () => {
    const sent = app({ app: { ok: true, version: "1.1.0", update: "1.2.0" } });
    renderRoute(<CheckCashingDevices />);
    expect(await screen.findByText(/Version 1\.2\.0 is ready/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Restart to update" }));
    expect(sent.map((m) => m.type)).toContain("app.restart");
    expect(screen.queryByText(/could not restart/)).not.toBeInTheDocument();
  });

  it("says when it could not restart", async () => {
    app({ app: { ok: true, version: "1.1.0", update: "1.2.0" }, restart: { ok: false } });
    renderRoute(<CheckCashingDevices />);
    await userEvent.click(await screen.findByRole("button", { name: "Restart to update" }));
    expect(await screen.findByText(/could not restart/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Restart to update" })).toBeEnabled();
  });
});

describe("the camera", () => {
  beforeEach(() => { app({}); });

  it("says when there is none, and sees one plugged in later", async () => {
    const cams = cameras([]);
    renderRoute(<CheckCashingDevices />);
    expect(await screen.findByText(/No camera was found/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Test the camera" })).not.toBeInTheDocument();
    cams.plugIn("Logitech C920");
    expect(await screen.findByText("Logitech C920")).toBeInTheDocument();
    expect(card("Camera").getByText("Connected")).toBeInTheDocument();
  });

  it("shows the picture, and turns off again", async () => {
    cameras([""]);
    renderRoute(<CheckCashingDevices />);
    expect(await screen.findByText("Test it to see its name")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Test the camera" }));
    await waitFor(() => expect(document.querySelector("video")).not.toBeNull());
    await userEvent.click(screen.getByRole("button", { name: "Turn it off" }));
    expect(document.querySelector("video")).toBeNull();
  });

  it("keeps the camera picked for the pictures on this computer", async () => {
    const { getUserMedia } = cameras(["Built-in", "Logitech C920"]);
    renderRoute(<CheckCashingDevices />);
    await userEvent.click(await screen.findByRole("button", { name: "Test the camera" }));
    await userEvent.selectOptions(
      await screen.findByRole("combobox", { name: "Camera for pictures" }), "Logitech C920");
    expect(chosenCamera()).toBe("cam1");
    await waitFor(() => expect(getUserMedia).toHaveBeenLastCalledWith(expect.objectContaining({
      video: expect.objectContaining({ deviceId: { ideal: "cam1" } }),
    })));
  });

  it("says when Windows blocks it", async () => {
    cameras(["Built-in"], vi.fn(() => Promise.reject(new DOMException("no", "NotAllowedError"))));
    renderRoute(<CheckCashingDevices />);
    await userEvent.click(await screen.findByRole("button", { name: "Test the camera" }));
    expect(await screen.findByText(/blocking the camera/)).toBeInTheDocument();
  });
});

describe("who sees it", () => {
  it("is a tab beside the rules for a manager", async () => {
    app({});
    renderRoute(<CheckCashingDevices />);
    expect(await screen.findByRole("tab", { name: "Fees and rules" }))
      .toHaveAttribute("href", "/check-cashing/settings");
    expect(screen.getByRole("tab", { name: "Devices" })).toBeInTheDocument();
  });

  it("opens for a cashier with no way to the rules", async () => {
    signInAs({ role: "employee", permissions: CASHIER });
    app({});
    renderRoute(<CheckCashingDevices />);
    expect(await screen.findByText("MagTek Excella STX")).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Fees and rules" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Settings" })).not.toBeInTheDocument();
  });

  it("gives a browser that still runs check cashing the Windows app for the scanner", async () => {
    api.useCheckDevice.mockReturnValue({
      ...api.useCheckDevice(), data: { ...api.useCheckDevice().data, state: "this", name: "Counter" },
    });
    renderRoute(<CheckCashingDevices />);
    expect(await screen.findByText(/A browser cannot see the scanner/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download for Windows" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Look again" })).not.toBeInTheDocument();
  });

  it("is in Spanish", async () => {
    setLanguage("es");
    app({ scanner: missing("no_driver"), app: { ok: true, version: "1.1.0", update: "1.2.0" } });
    renderRoute(<CheckCashingDevices />);
    await screen.findByText(/1\.2\.0/);
    await screen.findByRole("link", { name: "Obtener el controlador de MagTek" });
    expect(englishLeftovers(document.body, ["devices.", "desk."])).toEqual([]);
  });
});
