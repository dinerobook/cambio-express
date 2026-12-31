import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AchPullByKey, AchPullModal, AchScheduleModal } from "./AchAutoReconcile";
import { ToastProvider } from "./ui";
import { scheduleSummary, type AchPullRow, type AchSetup } from "../api/batches";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { TEST_ADMIN } from "../test/setup";

// ACH auto-reconcile's popups (owner, 2026-12-14; opened from
// Settings → Money services and from Reconcile since 2026-12-16):
//   - each company's calendar is set up once in a popup (which bank
//     day takes each sales day, the daily book figures, the bank's
//     words) and saved to the server as one 7-letter day string;
//   - the pull popup: pick the bank row and Accept (a note is needed
//     when the amount is off), or Unmatch after a confirm;
//   - every change needs batches.update: without it the buttons are
//     gone and the popup is view only.

const useAchSetup = vi.fn();
const useAchPull = vi.fn();
const saveAchSchedule = vi.fn();
const deleteAchSchedule = vi.fn();
const runAch = vi.fn();
const acceptAchPull = vi.fn();
const unmatchAchPull = vi.fn();
const changeAchDays = vi.fn();

vi.mock("../api/batches", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/batches")>();
  return {
    ...real,
    useAchSetup: () => useAchSetup(),
    useAchPull: (...a: unknown[]) => useAchPull(...a),
    saveAchSchedule: (...a: unknown[]) => saveAchSchedule(...a),
    deleteAchSchedule: (...a: unknown[]) => deleteAchSchedule(...a),
    runAch: (...a: unknown[]) => runAch(...a),
    acceptAchPull: (...a: unknown[]) => acceptAchPull(...a),
    unmatchAchPull: (...a: unknown[]) => unmatchAchPull(...a),
    changeAchDays: (...a: unknown[]) => changeAchDays(...a),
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
    small_difference: 5,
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
  day_choices: [
    { day: "2026-12-09", has_book: true, total: 200, in_pull: false, pull_day: "2026-12-11", taken: false },
    { day: "2026-12-10", has_book: true, total: 505, in_pull: true, pull_day: "2026-12-14", taken: false },
    { day: "2026-12-11", has_book: false, total: 495, in_pull: true, pull_day: "2026-12-14", taken: false },
  ],
  suggestion: null,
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

function wrap(ui: React.ReactNode, qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter>{ui}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

/** A company's calendar popup: a new one, or Intermex's. */
function renderSchedule(schedule: typeof INTERMEX | null = null) {
  return wrap(<AchScheduleModal setup={setup().data} schedule={schedule} onClose={vi.fn()} />);
}

/** One pull's popup. */
function renderPull(row: AchPullRow = pull(), qc?: QueryClient) {
  return wrap(<AchPullModal row={row} onClose={vi.fn()} />, qc);
}

const apiError = (code: string) =>
  new ApiError(409, code, { detail: { code, message: code } });

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  useAchSetup.mockReturnValue(setup());
  useAchPull.mockReturnValue({ data: DETAIL, isLoading: false });
  for (const f of [saveAchSchedule, deleteAchSchedule, runAch, acceptAchPull, unmatchAchPull, changeAchDays]) {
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

describe("ACH popups", () => {
  it("adds a company's calendar in a popup", async () => {
    renderSchedule();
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
    renderSchedule();
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("checkbox", { name: "− Commission" })).not.toBeChecked();
    await userEvent.selectOptions(within(dialog).getByLabelText("Pull"), "money_orders");
    expect(within(dialog).queryByRole("checkbox", { name: "Sends" })).not.toBeInTheDocument();
    expect(within(dialog).getByRole("checkbox", { name: "Company charge" })).toBeChecked();
  });

  it("shows the server's refusal in the person's words", async () => {
    saveAchSchedule.mockRejectedValue(apiError("duplicate"));
    renderSchedule(INTERMEX);
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText(/already has a schedule/)).toBeInTheDocument();
    expect(saveAchSchedule.mock.calls[0][0]).toBe(5);
  });

  it("deletes a calendar only after the confirm", async () => {
    renderSchedule(INTERMEX);
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    expect(deleteAchSchedule).not.toHaveBeenCalled();
    const confirm = screen.getByRole("dialog", { name: /Delete this ACH schedule/ });
    await userEvent.click(within(confirm).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteAchSchedule).toHaveBeenCalledWith(5));
  });

  it("accepts the picked bank row; an off amount needs a note", async () => {
    renderPull();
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
    renderPull();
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
    renderPull(pull(), qc);
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: /990/ }));
    await userEvent.type(within(dialog).getByLabelText(/Note/), "Bonus");
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ["monthly"] }));
    expect(spy).toHaveBeenCalledWith({ queryKey: ["bank"] });
    expect(spy).toHaveBeenCalledWith({ queryKey: ["batches"] });
  });

  it("can keep the difference off the P&L", async () => {
    renderPull();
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
    renderPull();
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
    renderPull();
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
    useAchPull.mockReturnValue({ data: { ...DETAIL, pull: done }, isLoading: false });
    renderPull(done);
    expect(within(screen.getByRole("dialog"))
      .getByText("$10.00 on the Monthly P&L as MT commission in bank")).toBeInTheDocument();
  });

  it("says which bank word it learned on Accept", async () => {
    acceptAchPull.mockResolvedValue({ pull: pull({ status: "reconciled" }), learned_word: "INTMXUSA" });
    renderPull();
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: /1,000/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    expect(await screen.findByText("Pull accepted. Bank lines with INTMXUSA now count as Intermex."))
      .toBeInTheDocument();
  });

  it("says why a pull is not reconciled", async () => {
    renderPull();
    expect(within(screen.getByRole("dialog"))
      .getByText("More than one bank debit is exactly this amount. Pick the right one below and Accept."))
      .toBeInTheDocument();
  });

  it("fixes the bank words in the popup and checks again", async () => {
    useAchPull.mockReturnValue({ data: { ...DETAIL, reason: "no_words" }, isLoading: false });
    renderPull();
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
      renderSchedule();
      await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Save" }));
      await waitFor(() => expect(saveAchSchedule).toHaveBeenCalled());
      expect(saveAchSchedule.mock.calls[0][1].starts_on).toBe("2026-11-17");
    } finally {
      vi.useRealTimers();
    }
  });

  it("unmatches a reconciled pull after the confirm", async () => {
    const done = pull({ status: "reconciled", bank_transaction_id: 71, bank_amount: 1000, bank_date: "2026-12-14" });
    useAchPull.mockReturnValue({ data: { ...DETAIL, pull: done }, isLoading: false });
    renderPull(done);
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Unmatch" }));
    const confirm = screen.getByRole("dialog", { name: /Unmatch this bank transaction/ });
    await userEvent.click(within(confirm).getByRole("button", { name: "Unmatch" }));
    await waitFor(() => expect(unmatchAchPull).toHaveBeenCalledWith({
      schedule_id: 5, scheduled_on: "2026-12-14",
    }));
  });

  it("is view only without batches.update", () => {
    setCurrentIdentity({
      ...TEST_ADMIN,
      permissions: TEST_ADMIN.permissions.filter((p) => p !== "batches.update"),
    });
    renderPull();
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Close" })).toBeInTheDocument();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    renderPull();
    expect(screen.getByText("Revisar coincidencia")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Aceptar" })).toBeInTheDocument();
  });
});

// A company late around a holiday took two pulls' days at once (owner,
// 2026-12-30): the store says which days the pull took.
describe("Change days", () => {
  const dialog = () => screen.getByRole("dialog");
  const saved = (over: Partial<AchPullRow> = {}) => ({ pull: pull(over), learned_word: "" });

  it("ticks another day in, with the amounts following, and saves", async () => {
    changeAchDays.mockResolvedValue(saved());
    const off = pull({ bank_transaction_id: 71, bank_amount: 1200, bank_date: "2026-12-14" });
    useAchPull.mockReturnValue({
      data: {
        ...DETAIL, pull: off, reason: "amount_off",
        candidates: [{ id: 71, date: "2026-12-14", amount: 1200, description: "INTERMEX ACH" }],
      },
      isLoading: false,
    });
    renderPull(off);
    await userEvent.click(within(dialog()).getByRole("button", { name: "Change days" }));
    const save = within(dialog()).getByRole("button", { name: "Save days" });
    expect(save).toBeDisabled();
    expect(within(dialog()).queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
    expect(within(dialog()).getByText("Now in the pull of Dec 11, 2026")).toBeInTheDocument();
    expect(within(dialog()).getByRole("row", { name: "Difference $200.00" })).toBeInTheDocument();
    await userEvent.click(within(dialog()).getByRole("checkbox", { name: /Dec 9/ }));
    expect(within(dialog()).getByRole("row", { name: "Expected $1,200.00" })).toBeInTheDocument();
    expect(within(dialog()).getByRole("row", { name: "Difference $0.00" })).toBeInTheDocument();
    await userEvent.click(save);
    await waitFor(() => expect(changeAchDays).toHaveBeenCalledWith({
      schedule_id: 5, scheduled_on: "2026-12-14",
      days: ["2026-12-09", "2026-12-10", "2026-12-11"],
    }));
    expect(await screen.findByText("Days saved")).toBeInTheDocument();
    // Back on the pull, to accept what is left.
    expect(await within(dialog()).findByRole("button", { name: "Accept" })).toBeInTheDocument();
  });

  it("offers the days that add up in one click, in place of the reason", async () => {
    changeAchDays.mockResolvedValue(saved({ scheduled_on: "2026-12-15", bank_day: "2026-12-15" }));
    const onClose = vi.fn();
    useAchPull.mockReturnValue({
      data: {
        ...DETAIL, reason: "no_words",
        suggestion: {
          scheduled_on: "2026-12-15", days: ["2026-12-10", "2026-12-11", "2026-12-12"],
          expected: 1500.5, bank_amount: 1499, bank_date: "2026-12-15",
        },
      },
      isLoading: false,
    });
    wrap(<AchPullModal row={pull({ status: "not_seen" })} onClose={onClose} />);
    expect(within(dialog()).getByText(
      "The bank took $1,499.00 on Dec 15, 2026. Dec 10 to Dec 12 adds up to $1,500.50.",
    )).toBeInTheDocument();
    expect(within(dialog()).queryByText(/No bank debit from/)).not.toBeInTheDocument();
    expect(within(dialog()).queryByLabelText(/^Words on the bank line/)).not.toBeInTheDocument();
    await userEvent.click(within(dialog()).getByRole("button", { name: "Use these days" }));
    await waitFor(() => expect(changeAchDays).toHaveBeenCalledWith({
      schedule_id: 5, scheduled_on: "2026-12-15",
      days: ["2026-12-10", "2026-12-11", "2026-12-12"],
    }));
    // The days are in the other pull now, so this one closes.
    expect(await screen.findByText("Days saved in the pull of Dec 15, 2026")).toBeInTheDocument();
    expect(onClose).toHaveBeenCalled();
  });

  it("is all the popup shows while ticking, with one row of buttons", async () => {
    renderPull();
    expect(within(dialog()).getByRole("radiogroup")).toBeInTheDocument();
    await userEvent.click(within(dialog()).getByRole("button", { name: "Change days" }));
    expect(within(dialog()).queryByRole("radiogroup")).not.toBeInTheDocument();
    expect(within(dialog()).getAllByRole("button").map((b) => b.textContent))
      .toEqual(expect.arrayContaining(["Cancel", "Save days"]));
    expect(within(dialog()).queryByRole("button", { name: "Close" })).not.toBeInTheDocument();
    await userEvent.click(within(dialog()).getByRole("button", { name: "Cancel" }));
    expect(within(dialog()).getByRole("radiogroup")).toBeInTheDocument();
  });

  it("leaves out the daily book parts no day has money in", () => {
    const parts = (sends: number, tax: number) => ({ sends, tax, payouts: 0 });
    const days = (tax: number) => [
      { day: "2026-12-10", has_book: true, parts: parts(500, tax), total: 500 + tax },
      { day: "2026-12-11", has_book: true, parts: parts(490, 0), total: 490 },
    ];
    const heads = () => within(dialog()).getAllByRole("columnheader").map((h) => h.textContent);
    useAchPull.mockReturnValue({ data: { ...DETAIL, days: days(5) }, isLoading: false });
    const { unmount } = renderPull();
    expect(heads()).toEqual(["Day", "Sends", "Federal tax", "Total"]);
    unmount();
    // One part alone is the total.
    useAchPull.mockReturnValue({ data: { ...DETAIL, days: days(0) }, isLoading: false });
    renderPull();
    expect(heads()).toEqual(["Day", "Total"]);
  });

  it("says what happens when no day is left", async () => {
    renderPull();
    await userEvent.click(within(dialog()).getByRole("button", { name: "Change days" }));
    await userEvent.click(within(dialog()).getByRole("checkbox", { name: /Dec 10/ }));
    await userEvent.click(within(dialog()).getByRole("checkbox", { name: /Dec 11/ }));
    expect(within(dialog()).getByText(
      "This pull did not run: its days go to the next pull of Intermex.")).toBeInTheDocument();
    await userEvent.click(within(dialog()).getByRole("button", { name: "Save days" }));
    await waitFor(() => expect(changeAchDays).toHaveBeenCalledWith(
      expect.objectContaining({ days: [] })));
  });

  it("keeps the days of a reconciled pull, and shows the server's refusal", async () => {
    changeAchDays.mockRejectedValue(apiError("day_taken"));
    useAchPull.mockReturnValue({
      data: {
        ...DETAIL,
        day_choices: [{ ...DETAIL.day_choices[0], taken: true }, ...DETAIL.day_choices.slice(1)],
      },
      isLoading: false,
    });
    renderPull();
    await userEvent.click(within(dialog()).getByRole("button", { name: "Change days" }));
    expect(within(dialog()).getByRole("checkbox", { name: /Dec 9/ })).toBeDisabled();
    expect(within(dialog()).getByText("In the pull of Dec 11, 2026, already reconciled"))
      .toBeInTheDocument();
    await userEvent.click(within(dialog()).getByRole("checkbox", { name: /Dec 11/ }));
    await userEvent.click(within(dialog()).getByRole("button", { name: "Save days" }));
    expect(await within(dialog()).findByText(
      "A day you ticked is in a pull that is already reconciled.")).toBeInTheDocument();
    // Cancel leaves everything as it was.
    await userEvent.click(within(dialog()).getByRole("button", { name: "Cancel" }));
    expect(within(dialog()).getByRole("button", { name: "Change days" })).toBeInTheDocument();
  });

  it("is not there for a reconciled pull, nor without batches.update", async () => {
    const done = pull({ status: "reconciled", bank_transaction_id: 71 });
    useAchPull.mockReturnValue({ data: { ...DETAIL, pull: done, day_choices: [] }, isLoading: false });
    const { unmount } = renderPull(done);
    expect(within(dialog()).queryByRole("button", { name: "Change days" })).not.toBeInTheDocument();
    unmount();
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["batches.read"] } as typeof TEST_ADMIN);
    useAchPull.mockReturnValue({
      data: {
        ...DETAIL,
        suggestion: {
          scheduled_on: "2026-12-14", days: ["2026-12-10"], expected: 1, bank_amount: 1,
          bank_date: "2026-12-14",
        },
      },
      isLoading: false,
    });
    renderPull();
    expect(within(dialog()).queryByRole("button", { name: "Change days" })).not.toBeInTheDocument();
    expect(within(dialog()).queryByRole("button", { name: "Use these days" })).not.toBeInTheDocument();
  });

  it("opens straight on the ticks when asked to", () => {
    wrap(<AchPullByKey scheduleId={5} scheduledOn="2026-12-14" changeDays onClose={vi.fn()} />);
    expect(within(dialog()).getByRole("button", { name: "Save days" })).toBeInTheDocument();
  });

  it("puts a small difference on ACH differences, no note needed", async () => {
    useAchPull.mockReturnValue({
      data: {
        ...DETAIL,
        candidates: [{ id: 74, date: "2026-12-14", amount: 996.95, description: "INTERMEX ACH" }],
      },
      isLoading: false,
    });
    renderPull();
    await userEvent.click(within(dialog()).getByRole("radio", { name: /996/ }));
    expect(within(dialog()).getByLabelText("Put the $3.05 difference on the Monthly P&L"))
      .toHaveValue("ach_differences");
    await userEvent.click(within(dialog()).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(acceptAchPull).toHaveBeenCalledWith(
      expect.objectContaining({ bank_transaction_id: 74, note: "", pl_slug: "ach_differences" })));
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    renderPull();
    await userEvent.click(within(dialog()).getByRole("button", { name: "Cambiar días" }));
    expect(within(dialog()).getByRole("button", { name: "Guardar días" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["ach.days", "ach.day", "ach.changeDays"])).toEqual([]);
  });
});
