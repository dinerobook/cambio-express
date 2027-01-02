import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DeskPage } from "./DeskPage";
import BadChecks from "../routes/BadChecks";
import CashCheck from "../routes/CashCheck";
import CheckCashingSettings from "../routes/CheckCashingSettings";
import CheckChecks from "../routes/CheckChecks";
import CheckCompanies from "../routes/CheckCompanies";
import CheckCompanyForm from "../routes/CheckCompanyForm";
import CheckCompliance from "../routes/CheckCompliance";
import CheckCustomerForm from "../routes/CheckCustomerForm";
import CheckCustomers from "../routes/CheckCustomers";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
import { fakeDeskApp, leaveDeskApp } from "../test/deskApp";
import { englishLeftovers } from "../test/i18n";
import { renderRoute, signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";
import appCss from "../styles.css?raw";
import frameCss from "./DeskPage.module.css?raw";

const routeSources = import.meta.glob<string>(
  ["../routes/Check*.tsx", "../routes/CashCheck*.tsx", "../routes/BadChecks*.tsx", "!../routes/*.test.tsx"],
  { query: "?raw", import: "default", eager: true },
);

// The check cashing app is a desk program on one computer
// (UI-STANDARDS §8; api/Modules/CheckCashing/INVARIANTS.md "One
// computer"): every page is a DeskPage that fills the window without
// page scrolling, refuses small screens, and shows a lock screen on
// any browser that is not the store's activated computer, where a
// manager can activate or move it.

const api = vi.hoisted(() => ({
  useCheckDevice: vi.fn(),
  activateCheckDevice: vi.fn(),
  switchOffCheckDevice: vi.fn(),
  useCheckSettings: vi.fn(),
  saveCheckSettings: vi.fn(),
}));

vi.mock("../api/checkCashing", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/checkCashing")>()),
  ...api,
}));

const CASHIER = ["check_cashing.create", "check_cashing.read", "check_cashing.update"];
const MANAGER = [...CASHIER, "check_cashing_manage.update"];

const ok = <T,>(data: T) => ({
  data, isLoading: false, isError: false, error: null, isFetching: false, refetch: vi.fn(),
});

const device = (state: "this" | "other" | "none") => ({
  state, name: state === "none" ? "" : "Front counter",
  activated_at: "2026-11-09T10:00:00Z", activated_by: "Maria",
  last_seen_at: "2026-11-09T12:00:00Z", next_move_at: "",
});

function Page() {
  return <DeskPage><p>The page itself</p></DeskPage>;
}

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  fakeDeskApp();
  signInAs({ permissions: [...TEST_ADMIN.permissions, ...MANAGER] });
  api.useCheckDevice.mockReturnValue(ok(device("this")));
  api.useCheckSettings.mockReturnValue(ok({
    default_fee_kind: "percent", default_fee_value: 1, base_charge: null,
    base_charge_under: null, expired_id_mode: "warn", daily_limit: null,
    legal_name: "", ein: "", street: "", city: "", state: "", zip_code: "",
    contact_name: "", contact_phone: "", msb_registration: "", gto_enabled: false, ofac_enabled: false,
  }));
});

afterEach(() => {
  leaveDeskApp();
  // @ts-expect-error -- jsdom has no matchMedia; a test may add one
  delete window.matchMedia;
});

describe("the activated computer", () => {
  it("shows the page on the store's computer", () => {
    renderRoute(<Page />);
    expect(screen.getByText("The page itself")).toBeInTheDocument();
  });

  it("lets a manager activate a computer that is not set up yet", async () => {
    api.useCheckDevice.mockReturnValue(ok(device("none")));
    api.activateCheckDevice.mockResolvedValue(device("this"));
    renderRoute(<Page />);
    expect(screen.queryByText("The page itself")).not.toBeInTheDocument();
    expect(screen.getByText("This computer is not activated for check cashing")).toBeInTheDocument();
    const go = screen.getByRole("button", { name: "Activate this computer" });
    expect(go).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/^Name of this computer/), " Front counter ");
    await userEvent.click(go);
    await waitFor(() => expect(api.activateCheckDevice).toHaveBeenCalledWith("Front counter"));
  });

  it("asks before moving check cashing from another computer", async () => {
    api.useCheckDevice.mockReturnValue(ok(device("other")));
    api.activateCheckDevice.mockResolvedValue(device("this"));
    renderRoute(<Page />);
    expect(screen.getByText("Check cashing is locked to Front counter")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/^Name of this computer/), "Back room");
    await userEvent.click(screen.getByRole("button", { name: "Move check cashing here" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/stop working on Front counter/)).toBeInTheDocument();
    expect(api.activateCheckDevice).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Move check cashing here" }));
    await waitFor(() => expect(api.activateCheckDevice).toHaveBeenCalledWith("Back room"));
  });

  it("shows the server's refusal (a phone) inside the screen", async () => {
    api.useCheckDevice.mockReturnValue(ok(device("none")));
    api.activateCheckDevice.mockRejectedValue(
      new ApiError(409, "Check cashing works on a desktop computer only.", {}),
    );
    renderRoute(<Page />);
    await userEvent.type(screen.getByLabelText(/^Name of this computer/), "Phone");
    await userEvent.click(screen.getByRole("button", { name: "Activate this computer" }));
    expect(await screen.findByText("Check cashing works on a desktop computer only."))
      .toBeInTheDocument();
  });

  it("tells a cashier to ask an Admin, with no activate button", () => {
    signInAs({ role: "employee", permissions: CASHIER });
    api.useCheckDevice.mockReturnValue(ok(device("other")));
    renderRoute(<Page />);
    expect(screen.getByText(/Ask an Admin to activate this computer/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Move check cashing/ })).not.toBeInTheDocument();
  });

  it("gives a plain browser the Windows app to download, and nothing to activate", () => {
    leaveDeskApp();
    api.useCheckDevice.mockReturnValue(ok(device("none")));
    renderRoute(<Page />);
    expect(screen.getByText(/works only in the DineroBook Check Desk app/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download for Windows" })).toHaveAttribute(
      "href", expect.stringMatching(/releases\/download\/check-desk\/DineroBookCheckDesk-Setup\.exe$/));
    expect(screen.queryByRole("button", { name: /Activate/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Get the MagTek driver" }))
      .toHaveAttribute("href", expect.stringContaining("magtek.com"));
    // Only the app sees the devices.
    expect(screen.queryByRole("link", { name: "Check the scanner and camera" })).not.toBeInTheDocument();
  });

  it("lets someone check the devices before the computer is activated", () => {
    api.useCheckDevice.mockReturnValue(ok(device("none")));
    renderRoute(<Page />);
    expect(screen.getByRole("link", { name: "Check the scanner and camera" }))
      .toHaveAttribute("href", "/check-cashing/settings/devices");
  });

  it("opens a page about the computer itself on any computer, in the app only", () => {
    api.useCheckDevice.mockReturnValue(ok(device("other")));
    const page = <DeskPage anyComputer><p>The devices</p></DeskPage>;
    const inApp = renderRoute(page);
    expect(screen.getByText("The devices")).toBeInTheDocument();
    inApp.unmount();
    leaveDeskApp();
    renderRoute(page);
    expect(screen.queryByText("The devices")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download for Windows" })).toBeInTheDocument();
  });

  it("still opens in a browser that was activated before the app", () => {
    leaveDeskApp();
    renderRoute(<Page />);
    expect(screen.getByText("The page itself")).toBeInTheDocument();
  });

  it("says when check cashing can move again, with no button until then", () => {
    api.useCheckDevice.mockReturnValue(ok({
      ...device("other"), next_move_at: "2026-12-30T12:00:00Z",
    }));
    renderRoute(<Page />);
    expect(screen.getByText(/It can move again after .*Dec 30.*DineroBook support/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Move check cashing/ })).not.toBeInTheDocument();
  });

  it("refuses a small screen", () => {
    window.matchMedia = vi.fn().mockReturnValue({
      matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn(),
    }) as never;
    renderRoute(<Page />);
    expect(screen.getByText("Check cashing works on a desktop computer")).toBeInTheDocument();
    expect(screen.queryByText("The page itself")).not.toBeInTheDocument();
  });

  it("is in Spanish", () => {
    setLanguage("es");
    api.useCheckDevice.mockReturnValue(ok(device("other")));
    renderRoute(<Page />);
    expect(englishLeftovers(document.body, ["checkCashing."])).toEqual([]);
  });
});

describe("signed in without a store", () => {
  // A superadmin who has not picked a store: every desk page shows the
  // same frame, title and one line (DeskNoStore), never a bare <p>.
  const pages: Array<[string, () => ReactElement, RegExp]> = [
    ["Cash a check", () => <CashCheck />, /Cash a check/],
    ["Checks", () => <CheckChecks />, /Checks/],
    ["Customers", () => <CheckCustomers />, /Customers/],
    ["Companies", () => <CheckCompanies />, /Companies/],
    ["Bad checks", () => <BadChecks />, /Bad checks/],
    ["Compliance", () => <CheckCompliance />, /Compliance/],
    ["New customer", () => <CheckCustomerForm />, /New customer/],
    ["New company", () => <CheckCompanyForm />, /New company/],
  ];
  for (const [name, Page, heading] of pages) {
    it(`${name} says to sign in to a store`, () => {
      signInAs({ role: "superadmin", store_id: null });
      renderRoute(<Page />);
      expect(screen.getByRole("heading", { level: 1, name: heading })).toBeInTheDocument();
      expect(screen.getByText("Sign in to a store to use check cashing.")).toBeInTheDocument();
    });
  }
});

describe("switching it off", () => {
  it("asks first on Settings, then switches off", async () => {
    api.switchOffCheckDevice.mockResolvedValue(device("none"));
    renderRoute(<CheckCashingSettings />);
    expect(screen.getByText(/Active on Front counter, activated by Maria/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Switch off check cashing here" }));
    const dialog = await screen.findByRole("dialog");
    expect(api.switchOffCheckDevice).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Switch off check cashing here" }));
    await waitFor(() => expect(api.switchOffCheckDevice).toHaveBeenCalled());
    expect(await screen.findByText("Check cashing switched off on this computer.")).toBeInTheDocument();
  });
});

describe("no page scrolling", () => {
  const files = [
    "CashCheck.tsx", "CheckCashingDevices.tsx", "CheckCustomers.tsx", "CheckCustomerForm.tsx",
    "CheckCompanies.tsx", "CheckCompanyForm.tsx", "CheckCashingSettings.tsx",
    "CheckChecks.tsx", "BadChecks.tsx", "CheckCompliance.tsx",
  ];

  it("puts every check cashing page in the desk frame, never PageShell", () => {
    const pages = Object.keys(routeSources).map((p) => p.replace("../routes/", ""));
    expect(pages.sort()).toEqual([...files].sort());
    for (const [f, src] of Object.entries(routeSources)) {
      // The two directories render the frame through CheckPartyList.
      expect(src, f).toMatch(/<(DeskPage|CheckPartyList)\b/);
      expect(src, f).not.toMatch(/<PageShell\b/);
    }
  });

  it("keeps the window from scrolling in the check cashing app", () => {
    expect(appCss).toMatch(/\.app-shell--desk \.app-content \{[^}]*overflow: hidden/);
    expect(appCss).toMatch(/\.app-shell--desk \.app-route \{[^}]*flex: 1/);
    expect(frameCss).toMatch(/\.page \{[^}]*overflow: hidden/);
    expect(frameCss).toMatch(/\.pane \{[^}]*overflow: auto/);
  });

  it("never squeezes the header so its subtitle paints over the first box", () => {
    // PageHeader's own min-height let the column shrink it to 40px:
    // "7 checks" and a customer's "Normal · Added at …" drew over
    // the card below. The fixed parts keep their height; the panes
    // take what is left.
    renderRoute(
      <DeskPage>
        <header data-testid="head">Checks</header>
      </DeskPage>,
    );
    expect(getComputedStyle(screen.getByTestId("head")).flexShrink).toBe("0");
    expect(frameCss).toMatch(/:where\(\.page > \*\) \{[^}]*flex-shrink: 0/);
  });
});
