import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AchAutoReconcile } from "./AchAutoReconcile";
import { ToastProvider } from "./ui";
import { scheduleSummary, type AchPullRow, type AchSetup } from "../api/batches";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { setLanguage } from "../i18n";
import { TEST_ADMIN } from "../test/setup";

// ACH auto-reconcile on the ACH batches page (owner, 2026-12-14):
//   - nothing shows while the store's switch is off;
//   - each company's calendar is set up once in a popup (which bank
//     day takes each sales day, the daily book figures, the bank's
//     words) and saved to the server as one 7-letter day string;
//   - the Expected pulls table lists each pull with its status; a row
//     opens the pull popup: pick the bank row and Accept (a note is
//     needed when the amount is off), or Unmatch after a confirm;
//   - every change needs batches.update: without it the buttons are
//     gone and the page is view only.

const useAchSetup = vi.fn();
const useAchPulls = vi.fn();
const useAchPull = vi.fn();
const saveAchSchedule = vi.fn();
const deleteAchSchedule = vi.fn();
const runAch = vi.fn();
const acceptAchPull = vi.fn();
const unmatchAchPull = vi.fn();

vi.mock("../api/batches", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/batches")>();
  return {
    ...real,
    useAchSetup: () => useAchSetup(),
    useAchPulls: () => useAchPulls(),
    useAchPull: (...a: unknown[]) => useAchPull(...a),
    saveAchSchedule: (...a: unknown[]) => saveAchSchedule(...a),
    deleteAchSchedule: (...a: unknown[]) => deleteAchSchedule(...a),
    runAch: (...a: unknown[]) => runAch(...a),
    acceptAchPull: (...a: unknown[]) => acceptAchPull(...a),
    unmatchAchPull: (...a: unknown[]) => unmatchAchPull(...a),
  };
});

const PARTS = [
  { key: "sends", stream: "transfers", sign: 1 },
  { key: "tax", stream: "transfers", sign: 1 },
  { key: "commission", stream: "transfers", sign: -1 },
  { key: "mo_amount", stream: "money_orders", sign: 1 },
  { key: "mo_charge", stream: "money_orders", sign: 1 },
] as const;

const INTERMEX = {
  id: 5, company: "Intermex", stream: "transfers" as const,
  pull_days: "000--00", bank_words: "INTERMEX", parts: ["sends", "tax"],
  tolerance: 0, starts_on: "2026-12-01", active: true,
};

const setup = (over: Partial<AchSetup> = {}): { data: AchSetup } => ({
  data: {
    enabled: true, companies: ["Intermex", "Maxi"], schedules: [INTERMEX],
    parts: [...PARTS], default_parts: { transfers: ["sends", "tax"], money_orders: ["mo_amount", "mo_charge"] },
    ...over,
  },
});

const pull = (over: Partial<AchPullRow> = {}): AchPullRow => ({
  schedule_id: 5, company: "Intermex", stream: "transfers",
  scheduled_on: "2026-12-14", bank_day: "2026-12-14",
  days: ["2026-12-10", "2026-12-11"], expected: 1000, status: "review",
  bank_description: "", note: "", method: "", pl_slug: "", ...over,
});

const DETAIL = {
  pull: pull(),
  days: [
    { day: "2026-12-10", has_book: true, parts: { sends: 500, tax: 5 }, total: 505 },
    { day: "2026-12-11", has_book: false, parts: { sends: 490, tax: 5 }, total: 495 },
  ],
  candidates: [
    { id: 71, date: "2026-12-14", amount: 1000, description: "INTERMEX ACH" },
    { id: 72, date: "2026-12-15", amount: 990, description: "INTERMEX ACH 2" },
  ],
  reason: "two_rows" as const,
  words: ["intermex"],
  window_first: "2026-12-11",
  window_last: "2026-12-15",
  income_lines: [
    { slug: "pl_mt_commission_in_bank", label: "MT commission in bank" },
    { slug: "pl_other_income_1", label: "Other income 1" },
  ],
  expense_lines: [{ slug: "pl_other_expense_1", label: "Bank fees" }],
  suggested_income: "pl_mt_commission_in_bank",
};

function renderIt(qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter><AchAutoReconcile /></MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

const apiError = (code: string) =>
  new ApiError(409, code, { detail: { code, message: code } });

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  useAchSetup.mockReturnValue(setup());
  useAchPulls.mockReturnValue({ data: { enabled: true, pulls: [pull()], to_review: 1 }, isLoading: false });
  useAchPull.mockReturnValue({ data: DETAIL, isLoading: false });
  for (const f of [saveAchSchedule, deleteAchSchedule, runAch, acceptAchPull, unmatchAchPull]) {
    f.mockReset().mockResolvedValue({ reconciled: 1, review: 0 });
  }
});

afterEach(() => setLanguage("en"));

describe("scheduleSummary", () => {
  it("groups sales days by the bank day that takes them", () => {
    expect(scheduleSummary("000--00")).toBe(
      "Monday, Tuesday, Wednesday, Saturday, Sunday → Monday",
    );
    expect(scheduleSummary("2--0000")).toBe(
      "Monday → Wednesday · Thursday, Friday, Saturday, Sunday → Monday",
    );
    expect(scheduleSummary("-------")).toBe("");
  });
});

describe("AchAutoReconcile", () => {
  it("shows nothing while the store's switch is off", () => {
    useAchSetup.mockReturnValue({ data: { ...setup().data, enabled: false } });
    const { container } = renderIt();
    expect(container).toBeEmptyDOMElement();
  });

  it("lists each company's calendar and the expected pulls", () => {
    renderIt();
    expect(screen.getByText("ACH schedule")).toBeInTheDocument();
    expect(screen.getByText("Intermex", { selector: "strong" })).toBeInTheDocument();
    expect(screen.getByText(/Saturday, Sunday → Monday/)).toBeInTheDocument();
    expect(screen.getByText("Expected pulls")).toBeInTheDocument();
    expect(screen.getByText("Check match")).toBeInTheDocument();
  });

  it("hides the pulls table until a company is set up", () => {
    useAchSetup.mockReturnValue(setup({ schedules: [] }));
    renderIt();
    expect(screen.getByText(/Set up each company once/)).toBeInTheDocument();
    expect(screen.queryByText("Expected pulls")).not.toBeInTheDocument();
  });

  it("adds a company's calendar in a popup", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: "Add a company" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Company/), "Maxi");
    await userEvent.selectOptions(within(dialog).getByLabelText("Thursday sales are taken on"), "0");
    await userEvent.selectOptions(within(dialog).getByLabelText("Friday sales are taken on"), "0");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "Federal tax" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saveAchSchedule).toHaveBeenCalled());
    const [id, body] = saveAchSchedule.mock.calls[0];
    expect(id).toBeNull();
    expect(body).toMatchObject({
      company: "Maxi", stream: "transfers", pull_days: "---00--", parts: ["sends"],
    });
  });

  it("switching to money orders offers their own figures", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: "Add a company" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("checkbox", { name: "− Commission" })).not.toBeChecked();
    await userEvent.selectOptions(within(dialog).getByLabelText("Pull"), "money_orders");
    expect(within(dialog).queryByRole("checkbox", { name: "Sends" })).not.toBeInTheDocument();
    expect(within(dialog).getByRole("checkbox", { name: "Company charge" })).toBeChecked();
  });

  it("shows the server's refusal in the person's words", async () => {
    saveAchSchedule.mockRejectedValue(apiError("duplicate"));
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText(/already has a schedule/)).toBeInTheDocument();
    expect(saveAchSchedule.mock.calls[0][0]).toBe(5);
  });

  it("deletes a calendar only after the confirm", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    expect(deleteAchSchedule).not.toHaveBeenCalled();
    const confirm = screen.getByRole("dialog", { name: /Delete this ACH schedule/ });
    await userEvent.click(within(confirm).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteAchSchedule).toHaveBeenCalledWith(5));
  });

  it("checks the bank on demand", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: "Check the bank now" }));
    await waitFor(() => expect(runAch).toHaveBeenCalled());
    expect(await screen.findByText("1 reconciled · 0 to check")).toBeInTheDocument();
  });

  it("accepts the picked bank row; an off amount needs a note", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("No daily book")).toBeInTheDocument();
    const accept = within(dialog).getByRole("button", { name: "Accept" });
    expect(accept).toBeDisabled();
    await userEvent.click(within(dialog).getByRole("radio", { name: /990/ }));
    const note = within(dialog).getByLabelText(/Note \(off by -\$10\.00\)/);
    await userEvent.type(note, "Fee taken");
    await userEvent.click(accept);
    await waitFor(() => expect(acceptAchPull).toHaveBeenCalledWith({
      schedule_id: 5, scheduled_on: "2026-12-14", bank_transaction_id: 72, note: "Fee taken",
      pl_slug: "pl_mt_commission_in_bank",
    }));
  });

  it("puts a smaller pull's difference on an income line, suggested first", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).queryByLabelText(/difference on the Monthly P&L/)).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("radio", { name: /990/ }));
    const line = within(dialog).getByLabelText("Put the $10.00 difference on the Monthly P&L");
    expect(line).toHaveValue("pl_mt_commission_in_bank");
    expect(within(line).queryByRole("option", { name: "Bank fees" })).not.toBeInTheDocument();
    await userEvent.selectOptions(line, "pl_other_income_1");
    await userEvent.type(within(dialog).getByLabelText(/Note/), "Bonus");
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(acceptAchPull).toHaveBeenCalledWith(
      expect.objectContaining({ bank_transaction_id: 72, pl_slug: "pl_other_income_1" })));
  });

  it("an Accept makes the bank and Monthly P&L screens read again", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const spy = vi.spyOn(qc, "invalidateQueries");
    acceptAchPull.mockResolvedValue({ pull: pull({ status: "accepted" }), learned_word: "" });
    renderIt(qc);
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: /990/ }));
    await userEvent.type(within(dialog).getByLabelText(/Note/), "Bonus");
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ["monthly"] }));
    expect(spy).toHaveBeenCalledWith({ queryKey: ["bank"] });
    expect(spy).toHaveBeenCalledWith({ queryKey: ["batches"] });
  });

  it("can keep the difference off the P&L", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: /990/ }));
    await userEvent.selectOptions(
      within(dialog).getByLabelText(/difference on the Monthly P&L/), "");
    await userEvent.type(within(dialog).getByLabelText(/Note/), "Timing");
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(acceptAchPull).toHaveBeenCalledWith(
      expect.objectContaining({ pl_slug: "" })));
  });

  it("offers expense lines when the bank took more, nothing picked first", async () => {
    useAchPull.mockReturnValue({
      data: {
        ...DETAIL,
        candidates: [{ id: 73, date: "2026-12-14", amount: 1025, description: "INTERMEX ACH" }],
      },
      isLoading: false,
    });
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: /1,025/ }));
    const line = within(dialog).getByLabelText("Put the $25.00 difference on the Monthly P&L");
    expect(line).toHaveValue("");
    expect(within(line).queryByRole("option", { name: "MT commission in bank" })).not.toBeInTheDocument();
    await userEvent.selectOptions(line, "pl_other_expense_1");
    await userEvent.type(within(dialog).getByLabelText(/Note/), "Fee");
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(acceptAchPull).toHaveBeenCalledWith(
      expect.objectContaining({ bank_transaction_id: 73, pl_slug: "pl_other_expense_1" })));
  });

  it("an exact amount sends no P&L line", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: /1,000/ }));
    expect(within(dialog).queryByLabelText(/difference on the Monthly P&L/)).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(acceptAchPull).toHaveBeenCalledWith(
      expect.objectContaining({ bank_transaction_id: 71, pl_slug: "" })));
  });

  it("an accepted pull says where its difference went on the P&L", async () => {
    const done = pull({
      status: "accepted", bank_transaction_id: 72, bank_amount: 990, bank_date: "2026-12-15",
      note: "Bonus", pl_slug: "pl_mt_commission_in_bank", pl_amount: 10,
    });
    useAchPulls.mockReturnValue({ data: { enabled: true, pulls: [done], to_review: 0 }, isLoading: false });
    useAchPull.mockReturnValue({ data: { ...DETAIL, pull: done }, isLoading: false });
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    expect(within(screen.getByRole("dialog"))
      .getByText("$10.00 on the Monthly P&L as MT commission in bank")).toBeInTheDocument();
  });

  it("says which bank word it learned on Accept", async () => {
    acceptAchPull.mockResolvedValue({ pull: pull({ status: "reconciled" }), learned_word: "INTMXUSA" });
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: /1,000/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    expect(await screen.findByText("Pull accepted. Bank lines with INTMXUSA now count as Intermex."))
      .toBeInTheDocument();
  });

  it("says why a pull is not reconciled", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    expect(within(screen.getByRole("dialog"))
      .getByText("More than one bank debit is exactly this amount. Pick the right one below and Accept."))
      .toBeInTheDocument();
  });

  it("fixes the bank words in the popup and checks again", async () => {
    useAchPull.mockReturnValue({ data: { ...DETAIL, reason: "no_words" }, isLoading: false });
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/No bank debit from .* has INTERMEX/)).toBeInTheDocument();
    const save = within(dialog).getByRole("button", { name: "Save and check again" });
    expect(save).toBeDisabled();
    const box = within(dialog).getByLabelText(/^Words on the bank line/);
    await userEvent.clear(box);
    await userEvent.type(box, "INTERMEX, INTMX");
    await userEvent.click(save);
    await waitFor(() => expect(runAch).toHaveBeenCalled());
    expect(saveAchSchedule).toHaveBeenCalledWith(5, expect.objectContaining({
      bank_words: "INTERMEX, INTMX", company: "Intermex", pull_days: "000--00",
    }));
  });

  it("starts a new company four weeks back", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-15T18:00:00Z"));
    try {
      renderIt();
      await userEvent.click(screen.getByRole("button", { name: "Add a company" }));
      await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Save" }));
      await waitFor(() => expect(saveAchSchedule).toHaveBeenCalled());
      expect(saveAchSchedule.mock.calls[0][1].starts_on).toBe("2026-11-17");
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows a pull a typed batch covers as done", () => {
    useAchPulls.mockReturnValue({
      data: { enabled: true, pulls: [pull({ status: "by_hand", bank_amount: 1000 })], to_review: 0 },
      isLoading: false,
    });
    renderIt();
    expect(screen.getByText("Typed batch")).toBeInTheDocument();
  });

  it("unmatches a reconciled pull after the confirm", async () => {
    const done = pull({ status: "reconciled", bank_transaction_id: 71, bank_amount: 1000, bank_date: "2026-12-14" });
    useAchPulls.mockReturnValue({ data: { enabled: true, pulls: [done], to_review: 0 }, isLoading: false });
    useAchPull.mockReturnValue({ data: { ...DETAIL, pull: done }, isLoading: false });
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Unmatch" }));
    const confirm = screen.getByRole("dialog", { name: /Unmatch this bank transaction/ });
    await userEvent.click(within(confirm).getByRole("button", { name: "Unmatch" }));
    await waitFor(() => expect(unmatchAchPull).toHaveBeenCalledWith({
      schedule_id: 5, scheduled_on: "2026-12-14",
    }));
  });

  it("is view only without batches.update", async () => {
    setCurrentIdentity({
      ...TEST_ADMIN,
      permissions: TEST_ADMIN.permissions.filter((p) => p !== "batches.update"),
    });
    renderIt();
    expect(screen.getByText("ACH schedule")).toBeInTheDocument();
    for (const name of ["Add a company", "Edit", "Check the bank now"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    await userEvent.click(screen.getByRole("button", { name: /Open the Intermex pull/ }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Close" })).toBeInTheDocument();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    renderIt();
    expect(screen.getByText("Calendario ACH")).toBeInTheDocument();
    expect(screen.getByText("Retiros esperados")).toBeInTheDocument();
    expect(screen.getByText("Revisar coincidencia")).toBeInTheDocument();
  });
});
