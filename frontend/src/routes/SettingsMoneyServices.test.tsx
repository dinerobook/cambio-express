import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";

import SettingsMoneyServices from "./SettingsMoneyServices";
import { ToastProvider } from "../components/ui/Toast";
import type { MTCompanyEntry } from "../api/account";
import type { MoneyServicesSettings } from "../api/moneyServices";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { tipText } from "../test/tips";

// Store settings → Money services (owner, 2026-12-14: all MSB setup in
// one spot). Companies open in a popup (what each handles, its money
// order charge); Add opens the same popup; Remove asks first. The
// Transfers card holds the federal tax rate, the countries and the
// receipt, behind one Save with the unsaved changes guard. Its own box,
// `money_services`; only where the store has Money services.

const useMoneyServices = vi.fn();
const updateMoneyServices = vi.fn();
const features = { current: ["module_money_services"] as string[] };

vi.mock("../api/moneyServices", async (orig) => ({
  ...(await orig<typeof import("../api/moneyServices")>()),
  useMoneyServices: () => useMoneyServices(),
  updateMoneyServices: (...a: unknown[]) => updateMoneyServices(...a),
}));
const useAchSetup = vi.fn();
vi.mock("../api/batches", async (orig) => ({
  ...(await orig<typeof import("../api/batches")>()),
  useAchSetup: (enabled?: boolean) => useAchSetup(enabled),
}));
vi.mock("../api/account", async (orig) => ({
  ...(await orig<typeof import("../api/account")>()),
  useSessionStatus: () => ({ isLoading: false, data: { features: features.current } }),
}));

const ALL_ON = { transfer: true, bill_payment: true, top_up: true, recharge: true };
const BANKS = [
  { key: "nizari", name: "Nizari Progressive Federal Credit Union",
    accounts: ["Operating account", "MSB account"],
    rules: ["REMOTE DEPOSIT FEE", "MSB MONTHLY FEE"] },
  { key: "other", name: "Another bank", accounts: ["MSB account"], rules: [] },
];

function settings(
  mt_companies: Array<Partial<MTCompanyEntry> & { name: string }>,
  extra: Partial<MoneyServicesSettings> = {},
): MoneyServicesSettings {
  return {
    mt_companies: mt_companies.map((c) => ({
      enabled: true, money_orders: true, money_order_charge: 0, services: { ...ALL_ON }, ...c,
    })),
    transfer_countries: ["Mexico", "Guatemala"],
    federal_tax_rate: 0.01,
    receipt_enabled: false,
    receipt_logo_url: "", receipt_footer: "", receipt_tax_id: "",
    msb_bank: null, msb_bank_account_id: null, msb_bank_since: "", ach_small_difference: 5,
    banks: BANKS,
    bank_accounts_connected: 1,
    bank_accounts: [], bank_accounts_visible: false,
    return_check_fee_default: 0,
    ...extra,
  };
}

function serve(s: MoneyServicesSettings) {
  useMoneyServices.mockReturnValue({
    data: { settings: s }, isLoading: false, isError: false, isFetching: false,
    error: null, refetch: vi.fn(),
  });
}

function signIn(permissions: string[]) {
  window.localStorage.setItem("db.identity", JSON.stringify({
    user_id: 1, username: "u", full_name: "U", role: "employee", store_id: 7,
    permissions,
  }));
}

let qc: QueryClient;
function renderTab() {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter><SettingsMoneyServices /></MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

const EDIT = ["money_services.read", "money_services.update"];
const openCompany = (name: string) =>
  userEvent.click(screen.getAllByLabelText(`Open ${name}`)[0]);
const dialog = () => screen.getByRole("dialog");
const svc = (name: string) => within(dialog()).getByRole("switch", { name });

beforeEach(() => {
  useAchSetup.mockReset().mockReturnValue({ data: undefined });
  setLanguage("en");
  features.current = ["module_money_services", "module_check_cashing"];
  signIn(EDIT);
  updateMoneyServices.mockReset().mockImplementation(
    async (body: { mt_companies?: MTCompanyEntry[] }) => ({
      settings: settings(body.mt_companies ?? [{ name: "Intermex" }]),
    }),
  );
});

describe("Money services → companies", () => {
  it("lists each company with what it handles and its charge", () => {
    serve(settings([
      { name: "Intermex", money_order_charge: 0.3 },
      { name: "Maxi", enabled: false, money_orders: false,
        services: { ...ALL_ON, top_up: false, recharge: false } },
    ]));
    renderTab();
    const maxi = screen.getAllByLabelText("Open Maxi")[0];
    expect(within(maxi).getByText("Hidden")).toBeInTheDocument();
    expect(within(maxi).getByText("Bill payments")).toBeInTheDocument();
    expect(within(maxi).queryByText("Top-ups")).toBeNull();
    expect(within(maxi).queryByText("Money orders")).toBeNull();
    const intermex = screen.getAllByLabelText("Open Intermex")[0];
    expect(within(intermex).getByText("$0.30")).toBeInTheDocument();
    expect(within(intermex).getByText("Shown")).toBeInTheDocument();
  });

  it("treats a company saved before the services existed as handling everything", async () => {
    serve(settings([{ name: "Barri", services: null }]));
    renderTab();
    await openCompany("Barri");
    for (const name of ["Money transfers", "Bill payments", "Top-ups", "Recharges", "Money orders"]) {
      expect(svc(name)).toBeChecked();
    }
  });

  it("saves what a company handles, the whole roster in one call", async () => {
    serve(settings([{ name: "Intermex" }, { name: "Maxi" }]));
    renderTab();
    await openCompany("Maxi");
    await userEvent.click(svc("Money transfers"));
    await userEvent.click(svc("Recharges"));
    await userEvent.click(within(dialog()).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalledWith({
      mt_companies: [
        expect.objectContaining({ name: "Intermex", services: ALL_ON }),
        expect.objectContaining({
          name: "Maxi", services: { ...ALL_ON, transfer: false, recharge: false },
        }),
      ],
    }));
    expect(await screen.findByText("Maxi saved.")).toBeInTheDocument();
  });

  it("shows the charge only while the company sells money orders", async () => {
    serve(settings([{ name: "Intermex", money_order_charge: 0.3 }]));
    renderTab();
    await openCompany("Intermex");
    const charge = within(dialog()).getByRole("textbox", { name: "Intermex charge per money order" });
    expect(charge).toHaveValue("0.30");
    await userEvent.click(svc("Money orders"));
    expect(within(dialog()).queryByRole("textbox", { name: /charge per money order/ })).toBeNull();
  });

  it("saves a charge per money order", async () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    await openCompany("Intermex");
    await userEvent.type(
      within(dialog()).getByRole("textbox", { name: "Intermex charge per money order" }), "0.30",
    );
    await userEvent.click(within(dialog()).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalledWith({
      mt_companies: [expect.objectContaining({ name: "Intermex", money_order_charge: 0.3 })],
    }));
  });

  it("locks the services of a hidden company", async () => {
    serve(settings([{ name: "Intermex" }, { name: "Maxi", enabled: false }]));
    renderTab();
    await openCompany("Maxi");
    expect(svc("Bill payments")).toBeDisabled();
    expect(within(dialog()).getByRole("switch", { name: "Show this company" })).toBeEnabled();
  });

  it("adds a company through the same popup", async () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    await userEvent.click(screen.getByRole("button", { name: "Add company" }));
    await userEvent.type(within(dialog()).getByRole("textbox", { name: "Company name" }), " Ria ");
    await userEvent.click(svc("Top-ups"));
    await userEvent.click(within(dialog()).getByRole("button", { name: "Add company" }));
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalledWith({
      mt_companies: [
        expect.objectContaining({ name: "Intermex" }),
        expect.objectContaining({
          name: "Ria", enabled: true, money_orders: true,
          services: { ...ALL_ON, top_up: false },
        }),
      ],
    }));
    expect(await screen.findByText("Ria added.")).toBeInTheDocument();
  });

  it.each([
    ["", "Type the company's name."],
    ["intermex", "intermex is already on the list."],
    ["Ria, Inc", "Company names can’t contain commas."],
  ])("refuses the name %j", async (typed, message) => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    await userEvent.click(screen.getByRole("button", { name: "Add company" }));
    if (typed) {
      await userEvent.type(within(dialog()).getByRole("textbox", { name: "Company name" }), typed);
    }
    await userEvent.click(within(dialog()).getByRole("button", { name: "Add company" }));
    expect(await within(dialog()).findByText(message)).toBeInTheDocument();
    expect(updateMoneyServices).not.toHaveBeenCalled();
  });

  it("shows the server's refusal inside the popup", async () => {
    const { ApiError } = await import("../lib/api");
    updateMoneyServices.mockRejectedValue(new ApiError(422, "At most 20 companies are supported.", null));
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    await userEvent.click(screen.getByRole("button", { name: "Add company" }));
    await userEvent.type(within(dialog()).getByRole("textbox", { name: "Company name" }), "Ria");
    await userEvent.click(within(dialog()).getByRole("button", { name: "Add company" }));
    expect(await within(dialog()).findByText("At most 20 companies are supported.")).toBeInTheDocument();
  });

  it("removes a company only after the confirm", async () => {
    serve(settings([{ name: "Intermex" }, { name: "Maxi" }]));
    renderTab();
    await userEvent.click(screen.getAllByRole("button", { name: "Remove" })[1]);
    expect(screen.getByText("Remove Maxi?")).toBeInTheDocument();
    expect(updateMoneyServices).not.toHaveBeenCalled();
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalledWith({
      mt_companies: [expect.objectContaining({ name: "Intermex" })],
    }));
    expect(await screen.findByText("Maxi removed.")).toBeInTheDocument();
  });

  it("keeps the last company", () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
  });

  it("refreshes the forms and the daily book after a save", async () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    const invalidate = vi.spyOn(qc, "invalidateQueries");
    await openCompany("Intermex");
    await userEvent.click(svc("Top-ups"));
    await userEvent.click(within(dialog()).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ["transfers", "choices"] }));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["dailybook"] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["monthly"] });
  });
});

describe("Money services → who may change it", () => {
  it("View alone: no Add, no Remove, the popup is read only, no Save", async () => {
    signIn(["money_services.read"]);
    serve(settings([{ name: "Intermex" }, { name: "Maxi" }]));
    renderTab();
    expect(screen.queryByRole("button", { name: "Add company" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
    expect(screen.getByRole("spinbutton", { name: /Federal tax rate/ })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    await openCompany("Maxi");
    expect(svc("Bill payments")).toBeDisabled();
    expect(within(dialog()).queryByRole("button", { name: "Save" })).toBeNull();
    expect(within(dialog()).getByRole("button", { name: "Close" })).toBeInTheDocument();
  });

  it("Store settings edit is not enough: it is the Money services box", () => {
    signIn(["settings.read", "settings.update", "money_services.read"]);
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    expect(screen.queryByRole("button", { name: "Add company" })).toBeNull();
  });

  it("says so where the store has no Money services", () => {
    features.current = [];
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    expect(screen.getByText("Money services is off for this store")).toBeInTheDocument();
    expect(screen.queryByText("Intermex")).toBeNull();
  });

  it("shows a load failure with Retry", () => {
    useMoneyServices.mockReturnValue({
      data: undefined, isLoading: false, isError: true, isFetching: false,
      error: new Error("boom"), refetch: vi.fn(),
    });
    renderTab();
    expect(screen.getByRole("button", { name: /Retry/ })).toBeInTheDocument();
  });
});

describe("Money services → transfers", () => {
  const save = () => screen.getByRole("button", { name: "Save" });
  const tax = () => screen.getByRole("spinbutton", { name: /Federal tax rate/ });
  const newCountry = () => screen.getByRole("textbox", { name: "New country" });

  it("saves the tax rate and countries, and not the roster", async () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    expect(save()).toBeDisabled();
    await userEvent.clear(tax());
    await userEvent.type(tax(), "1.5");
    await userEvent.type(newCountry(), "Cuba{Enter}");
    await userEvent.click(screen.getByRole("button", { name: "Remove Guatemala" }));
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    await userEvent.click(save());
    // The form's own fields only (the bank card is part of it); never
    // the roster, which the company popup saves.
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalledWith({
      federal_tax_rate: 0.015, transfer_countries: ["Mexico", "Cuba"],
      msb_bank: "", return_check_fee_default: 0, ach_small_difference: 5,
    }));
  });

  it("sets the small ACH difference Reconcile accepts in one click", async () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    const box = screen.getByLabelText(/Small ACH difference/);
    // How it is used waits behind the (i).
    expect(screen.queryByText(/always ask/)).not.toBeInTheDocument();
    expect(tipText(screen.getByText("Small ACH difference"))).toMatch(/always ask/);
    expect(box).toHaveValue("5.00");
    await userEvent.clear(box);
    await userEvent.type(box, "2.5");
    await userEvent.click(save());
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalledWith(
      expect.objectContaining({ ach_small_difference: 2.5 })));
  });

  it("refuses a tax rate out of range", async () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    await userEvent.clear(tax());
    await userEvent.type(tax(), "150");
    await userEvent.click(save());
    expect(await screen.findByText("The federal tax rate must be between 0 and 100%.")).toBeInTheDocument();
    expect(updateMoneyServices).not.toHaveBeenCalled();
  });

  it.each([
    ["mexico", "mexico is already on the list."],
    ["Korea, South", "Country names can’t contain commas."],
  ])("refuses the country %j", async (typed, message) => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    await userEvent.type(newCountry(), typed);
    await userEvent.click(screen.getByRole("button", { name: "Add country" }));
    expect(await screen.findByText(message)).toBeInTheDocument();
  });

  it("keeps at least one country", () => {
    serve(settings([{ name: "Intermex" }], { transfer_countries: ["Mexico"] }));
    renderTab();
    expect(screen.getByRole("button", { name: "Remove Mexico" })).toBeDisabled();
  });

  it("shows the receipt only where the platform switched it on, and saves it", async () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    expect(screen.queryByText("Transfer receipt")).toBeNull();
  });

  it("saves the receipt with the card when it is on", async () => {
    serve(settings([{ name: "Intermex" }], { receipt_enabled: true, receipt_footer: "Hi" }));
    renderTab();
    await userEvent.type(screen.getByRole("textbox", { name: "Tax ID on the receipt" }), "12-345");
    await userEvent.click(save());
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalledWith(expect.objectContaining({
      receipt_tax_id: "12-345", receipt_footer: "Hi", receipt_logo_url: "",
    })));
  });

  it("keeps Unsaved changes on a refused save", async () => {
    updateMoneyServices.mockRejectedValue(new Error("network"));
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    await userEvent.click(screen.getByRole("button", { name: "Remove Guatemala" }));
    await userEvent.click(save());
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalled());
    expect(await screen.findByText("Unsaved changes")).toBeInTheDocument();
  });
});

describe("Money services → also set up elsewhere", () => {
  it("links only the pages the person may open", () => {
    signIn([...EDIT, "batches.read", "bank_sync.read"]);
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    expect(screen.getByRole("link", { name: "ACH batches" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Bank & rules" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "P&L categories" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Check cashing settings" })).toBeNull();
  });

  it("hides the card when nothing is open to the person", () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    expect(screen.queryByText("Also set up elsewhere")).toBeNull();
  });
});

// Owner, 2026-12-26: "download it from their login on backoffice".
describe("Money services → the check cashing app for Windows", () => {
  it("is offered where the store has check cashing", () => {
    features.current = ["module_money_services", "check_desk"];
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    expect(screen.getByText("Check cashing app for Windows")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download for Windows" })).toHaveAttribute(
      "href", expect.stringMatching(/DineroBookCheckDesk-Setup\.exe$/));
  });

  it("is not shown to a store without it", () => {
    features.current = ["module_money_services"];
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    expect(screen.queryByText("Check cashing app for Windows")).toBeNull();
  });
});

describe("Money services in Spanish", () => {
  it("reads in Spanish, popup included", async () => {
    setLanguage("es");
    signIn([...EDIT, "batches.read"]);
    serve(settings([
      { name: "Intermex" }, { name: "Maxi", enabled: false },
    ], { receipt_enabled: true }));
    renderTab();
    expect(screen.getByText("Compañías de envío de dinero")).toBeInTheDocument();
    expect(screen.getByText("Países de envío")).toBeInTheDocument();
    expect(screen.getAllByText("Oculta").length).toBeGreaterThan(0);
    expect(englishLeftovers(document.body, ["money."])).toEqual([]);
    await userEvent.click(screen.getAllByLabelText("Abrir Maxi")[0]);
    expect(within(dialog()).getByText("Lo que maneja")).toBeInTheDocument();
    expect(englishLeftovers(dialog(), ["money."])).toEqual([]);
  });
});

describe("Money services → bank for money services", () => {
  const save = () => userEvent.click(screen.getByRole("button", { name: "Save" }));
  const bankBox = () => screen.getByRole("combobox", { name: "Bank" });
  const confirmBank = async () => {
    const d = await screen.findByRole("dialog", { name: "Change the bank?" });
    await userEvent.click(within(d).getByRole("button", { name: "Change bank" }));
  };

  it("a new bank is confirmed in a popup that asks the day its rules start", async () => {
    serve(settings([{ name: "Intermex" }], { msb_bank: "other" }));
    renderTab();
    await userEvent.selectOptions(bankBox(), "nizari");
    await save();
    const d = await screen.findByRole("dialog", { name: "Change the bank?" });
    expect(d).toHaveTextContent(/Rows before it keep the answers they have/);
    expect(updateMoneyServices).not.toHaveBeenCalled();
    const day = within(d).getByLabelText("Its rules apply from");
    await userEvent.clear(day);
    await userEvent.type(day, "2026-12-01");
    await userEvent.click(within(d).getByRole("button", { name: "Change bank" }));
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalled());
    expect(updateMoneyServices.mock.calls[0][0]).toEqual(expect.objectContaining({
      msb_bank: "nizari", msb_bank_since: "2026-12-01",
    }));
  });

  it("cancelling the bank popup saves nothing", async () => {
    serve(settings([{ name: "Intermex" }], { msb_bank: "other" }));
    renderTab();
    await userEvent.selectOptions(bankBox(), "nizari");
    await save();
    const d = await screen.findByRole("dialog", { name: "Change the bank?" });
    await userEvent.click(within(d).getByRole("button", { name: "Cancel" }));
    expect(updateMoneyServices).not.toHaveBeenCalled();
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
  });

  it("a save that keeps the bank asks nothing and sends no day", async () => {
    serve(settings([{ name: "Intermex" }], { msb_bank: "nizari" }));
    renderTab();
    await userEvent.click(screen.getByRole("button", { name: "Remove Guatemala" }));
    await save();
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(updateMoneyServices.mock.calls[0][0]).not.toHaveProperty("msb_bank_since");
  });

  it("says from when the bank's rules apply and links Bank & rules", () => {
    signIn([...EDIT, "bank_sync.read"]);
    serve(settings([{ name: "Intermex" }], { msb_bank: "nizari", msb_bank_since: "2026-12-01" }));
    renderTab();
    expect(screen.getByText("Its rules apply to bank rows from Dec 1, 2026.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Turn these rules on or off in Bank & rules" }))
      .toHaveAttribute("href", "/bank/rules");
  });

  it("says the rules stay as they are while no bank is picked", () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    expect(bankBox()).toHaveValue("");
    expect(screen.getByText(/the bank charge rules stay as they are today/)).toBeInTheDocument();
    expect(screen.queryByText(/Accounts to connect/)).toBeNull();
  });

  it("shows how many accounts Nizari needs, how many are connected and its rules", async () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    await userEvent.selectOptions(bankBox(), "nizari");
    expect(screen.getByText("Accounts to connect (2)")).toBeInTheDocument();
    expect(screen.getByText("Operating account")).toBeInTheDocument();
    expect(screen.getByText("1 of 2 connected")).toBeInTheDocument();
    expect(screen.getByText("REMOTE DEPOSIT FEE")).toBeInTheDocument();
    await userEvent.selectOptions(bankBox(), "other");
    expect(screen.getByText("Accounts to connect (1)")).toBeInTheDocument();
    expect(screen.getByText("1 of 1 connected")).toBeInTheDocument();
    expect(screen.getByText(/None built in/)).toBeInTheDocument();
  });

  it("saves the bank and the default returned check fee, never the account it cannot see", async () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    await userEvent.selectOptions(bankBox(), "nizari");
    expect(screen.queryByRole("combobox", { name: "MSB account" })).toBeNull();
    const fee = screen.getByRole("textbox", { name: "Default returned check fee" });
    await userEvent.clear(fee);
    await userEvent.type(fee, "25");
    await save();
    await confirmBank();
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalled());
    const body = updateMoneyServices.mock.calls[0][0];
    expect(body.msb_bank).toBe("nizari");
    expect(body.return_check_fee_default).toBe(25);
    expect(body).not.toHaveProperty("msb_bank_account_id");
  });

  it("picks the MSB account from the connected ones for who may see the bank", async () => {
    serve(settings([{ name: "Intermex" }], {
      msb_bank: "nizari", bank_accounts_visible: true, bank_accounts_connected: 2,
      bank_accounts: [
        { id: 4, label: "••0210", last4: "0210" },
        { id: 5, label: "MSB checking", last4: "0230" },
      ],
    }));
    renderTab();
    const account = screen.getByRole("combobox", { name: "MSB account" });
    expect(screen.getByRole("option", { name: "MSB checking ••0230" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "••0210" })).toBeInTheDocument();
    await userEvent.selectOptions(account, "5");
    expect(screen.getByText("2 of 2 connected")).toBeInTheDocument();
    await save();
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalled());
    expect(updateMoneyServices.mock.calls[0][0].msb_bank_account_id).toBe(5);
  });

  it("hides the default returned check fee when returned checks are off, and leaves it alone", async () => {
    features.current = ["module_money_services"];
    serve(settings([{ name: "Intermex" }], { return_check_fee_default: 15 }));
    renderTab();
    expect(screen.queryByRole("textbox", { name: "Default returned check fee" })).toBeNull();
    expect(screen.queryByText("Returned checks")).toBeNull();
    await userEvent.selectOptions(bankBox(), "nizari");
    await save();
    await confirmBank();
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalled());
    const body = updateMoneyServices.mock.calls[0][0];
    expect(body.msb_bank).toBe("nizari");
    expect(body).not.toHaveProperty("return_check_fee_default");
  });

  it("is read only for view-only", () => {
    signIn(["money_services.read"]);
    serve(settings([{ name: "Intermex" }], { msb_bank: "other" }));
    renderTab();
    expect(bankBox()).toBeDisabled();
    expect(screen.getByRole("textbox", { name: "Default returned check fee" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });

  it("asks before leaving with an unsaved bank", async () => {
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    await userEvent.selectOptions(bankBox(), "other");
    expect(await screen.findByText("Unsaved changes")).toBeInTheDocument();
  });

  it("reads the bank card in Spanish", async () => {
    setLanguage("es");
    serve(settings([{ name: "Intermex" }], { msb_bank: "nizari" }));
    renderTab();
    expect(screen.getByText("Banco para servicios de dinero")).toBeInTheDocument();
    expect(screen.getByText("Cuentas por conectar (2)")).toBeInTheDocument();
    expect(screen.getByText("Cheques devueltos")).toBeInTheDocument();
  });
});

describe("Money services → agent number", () => {
  it("saves the company's agent number from its popup", async () => {
    serve(settings([{ name: "Intermex", agent_number: "" }]));
    renderTab();
    await openCompany("Intermex");
    const box = within(dialog()).getByRole("textbox", { name: "Agent number" });
    await userEvent.type(box, "A-77");
    await userEvent.click(within(dialog()).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateMoneyServices).toHaveBeenCalled());
    const roster = updateMoneyServices.mock.calls[0][0].mt_companies;
    expect(roster[0].agent_number).toBe("A-77");
  });
});

describe("Money services → a company's ACH schedule", () => {
  const INTERMEX_ACH = {
    id: 5, company: "Intermex", stream: "transfers" as const,
    pull_days: "000--00", bank_words: "INTERMEX", parts: ["sends"],
    tolerance: 0, starts_on: "2026-12-01", active: true,
  };
  const achOn = (schedules = [INTERMEX_ACH]) => useAchSetup.mockReturnValue({
    data: {
      enabled: true, companies: ["Intermex", "Maxi"], schedules,
      parts: [{ key: "sends", stream: "transfers", sign: 1 }],
      default_parts: { transfers: ["sends"], money_orders: [] },
    },
  });

  it("shows the company's schedule and opens it in place of the popup", async () => {
    signIn([...EDIT, "batches.read", "batches.update"]);
    achOn();
    serve(settings([{ name: "Intermex" }, { name: "Maxi" }]));
    renderTab();
    expect(useAchSetup).toHaveBeenCalledWith(true);
    await openCompany("Intermex");
    expect(within(dialog()).getByText("ACH schedule")).toBeInTheDocument();
    expect(within(dialog()).getByText("Money transfers", { selector: "strong" })).toBeInTheDocument();
    await userEvent.click(within(dialog()).getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("dialog", { name: "ACH schedule · Intermex" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Intermex" })).toBeNull();
  });

  it("adds a schedule for the company it was opened from", async () => {
    signIn([...EDIT, "batches.read", "batches.update"]);
    achOn();
    serve(settings([{ name: "Intermex" }, { name: "Maxi" }]));
    renderTab();
    await openCompany("Maxi");
    expect(within(dialog()).getByText("No ACH schedule yet.")).toBeInTheDocument();
    await userEvent.click(within(dialog()).getByRole("button", { name: "Add ACH schedule" }));
    const ach = screen.getByRole("dialog", { name: "New ACH schedule" });
    expect(within(ach).getByRole("combobox", { name: /Company/ })).toHaveValue("Maxi");
  });

  it("lets view-only batches see the schedule but not change it", async () => {
    signIn([...EDIT, "batches.read"]);
    achOn();
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    await openCompany("Intermex");
    expect(within(dialog()).getByText("Money transfers", { selector: "strong" })).toBeInTheDocument();
    expect(within(dialog()).queryByRole("button", { name: "Edit" })).toBeNull();
    expect(within(dialog()).queryByRole("button", { name: "Add ACH schedule" })).toBeNull();
  });

  it("is not shown without batches access, while ACH is off, or when adding", async () => {
    achOn();
    serve(settings([{ name: "Intermex" }]));
    renderTab();
    expect(useAchSetup).toHaveBeenCalledWith(false);
    useAchSetup.mockReturnValue({ data: undefined });
    await openCompany("Intermex");
    expect(within(dialog()).queryByText("ACH schedule")).toBeNull();
    await userEvent.keyboard("{Escape}");

    signIn([...EDIT, "batches.read"]);
    useAchSetup.mockReturnValue({ data: { enabled: false, companies: [], schedules: [], parts: [], default_parts: {} } });
    await userEvent.click(screen.getByRole("button", { name: "Add company" }));
    expect(within(dialog()).queryByText("ACH schedule")).toBeNull();
  });
});
