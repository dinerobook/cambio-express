import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import LotteryDaySheet from "./LotteryDaySheet";
import { ToastProvider } from "./ui";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// The Lottery day sheet (owner, 2026-12-15): the terminal's receipt
// typed against the register's lottery departments; the difference is
// the lottery over / short, which joins the Daily book's.

const useLotterySheet = vi.fn();
const saveLotterySheet = vi.fn();
const clearLotterySheet = vi.fn();

vi.mock("../api/lottery", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/lottery")>();
  return {
    ...real,
    useLotterySheet: (day: string) => useLotterySheet(day),
    saveLotterySheet: (...a: unknown[]) => saveLotterySheet(...a),
    clearLotterySheet: (...a: unknown[]) => clearLotterySheet(...a),
  };
});

const ROWS = [
  { key: "online_sales", receipt_cents: 8_100, register_cents: 8_000, own_cents: 8_000, over_short_cents: -100, typed: false },
  { key: "settlements", receipt_cents: 30_000, register_cents: 30_000, own_cents: 30_000, over_short_cents: 0, typed: false },
  { key: "net_cashes", receipt_cents: 500, register_cents: 500, own_cents: 500, over_short_cents: 0, typed: false },
  { key: "inst_cashes", receipt_cents: 12_300, register_cents: 12_000, own_cents: 12_000, over_short_cents: 300, typed: false },
];
const SHEET = {
  date: "2026-09-14", saved: true,
  values: {
    online_sales: 8_100, net_cashes: 500, inst_cashes: 12_300,
    settlements: 30_000, adjustments: 0, commissions: 1_000,
  },
  settlements_register: null, rows: ROWS,
  balance_cents: 8_100 - 500 - 12_300 + 30_000 - 1_000,
  over_short_cents: 200, updated_at: null, is_locked: false,
};
const answer = { data: SHEET, isLoading: false, isError: false, refetch: vi.fn() };

function renderSheet() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter>
          <LotteryDaySheet />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  useLotterySheet.mockReset().mockReturnValue(answer);
  saveLotterySheet.mockReset().mockResolvedValue(SHEET);
});
afterEach(() => setLanguage("en"));

describe("Lottery day sheet", () => {
  it("shows the receipt, the register under it, the balance and the over / short", () => {
    renderSheet();
    expect(screen.getByText("$243.00")).toBeInTheDocument();
    expect(screen.getByText("$2.00")).toBeInTheDocument();
    expect(screen.getByText("Register $80.00")).toBeInTheDocument();
    expect(screen.getByText("Register $120.00")).toBeInTheDocument();
  });

  it("works the over / short out as you type and saves cents", async () => {
    const user = userEvent.setup();
    renderSheet();
    const inst = screen.getByLabelText("Inst cashes / Inst credit");
    await user.clear(inst);
    await user.type(inst, "120");
    // Online sales still 1.00 short of the register: −1.00.
    expect(await screen.findByText("-$1.00")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveLotterySheet).toHaveBeenCalledTimes(1));
    expect(saveLotterySheet.mock.calls[0]).toEqual([expect.any(String), {
      // Only what was changed: another person's figure stays theirs.
      inst_cashes: 12_000,
    }]);
    expect(await screen.findByText("Lottery day sheet saved.")).toBeInTheDocument();
  });

  it("lets the register's settlements be typed and taken back", async () => {
    const user = userEvent.setup();
    renderSheet();
    const box = screen.getByLabelText("Register's scratch-off sales (for settlements)");
    await user.clear(box);
    await user.type(box, "275");
    expect(screen.getByText("Register $275.00")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Use the register's figure" }));
    expect(screen.queryByText("Register $275.00")).not.toBeInTheDocument();
  });

  it("does not fill the register's settlements itself while they are retyped", async () => {
    const user = userEvent.setup();
    renderSheet();
    const box = screen.getByLabelText("Register's scratch-off sales (for settlements)");
    await user.click(box);
    await user.keyboard("{Backspace}{Backspace}{Backspace}");
    expect(box).toHaveValue("");
    await user.type(box, "320");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveLotterySheet).toHaveBeenCalledWith(
      expect.any(String), { settlements_register: 32_000 }));
  });

  it("gives the register's figure back when the box is left empty", async () => {
    const user = userEvent.setup();
    renderSheet();
    const box = screen.getByLabelText("Register's scratch-off sales (for settlements)");
    await user.clear(box);
    await user.tab();
    expect(box).toHaveValue("300.00");
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
  });

  it("shows one payouts row when the store rings both prizes together", () => {
    useLotterySheet.mockReturnValue({
      ...answer,
      data: {
        ...SHEET,
        rows: [
          ROWS[0], ROWS[1],
          { key: "payouts", receipt_cents: 12_800, register_cents: 12_000, own_cents: 12_000, over_short_cents: 800, typed: false },
        ],
      },
    });
    renderSheet();
    expect(screen.getByText("Register payouts (both kinds) $120.00")).toBeInTheDocument();
  });

  it("takes a negative adjustment and saves it as minus cents", async () => {
    const user = userEvent.setup();
    renderSheet();
    const adj = screen.getByLabelText("Adjustments");
    await user.type(adj, "-12.50");
    expect(adj).toHaveValue("-12.50");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveLotterySheet).toHaveBeenCalledTimes(1));
    expect(saveLotterySheet.mock.calls[0][1]).toMatchObject({ adjustments: -1_250 });
  });

  it("shows no over / short on a day nobody typed, until a figure is typed", async () => {
    const user = userEvent.setup();
    const empty = {
      ...SHEET, saved: false, over_short_cents: 0, balance_cents: 0,
      values: {
        online_sales: 0, net_cashes: 0, inst_cashes: 0,
        settlements: 0, adjustments: 0, commissions: 0,
      },
    };
    useLotterySheet.mockReturnValue({ ...answer, data: empty });
    renderSheet();
    const card = screen.getByText("Lottery over / short").parentElement!;
    // The register took $80 online and $300 of settlements, but with
    // no receipt there is nothing to compare.
    expect(card).toHaveTextContent("—");
    await user.type(screen.getByLabelText("Net online sales"), "80");
    // Typed: the comparison starts (settlements $300 not on the receipt yet,
    // prizes $5 + $120 paid by the register).
    expect(card).toHaveTextContent("$");
  });

  it("shows no over / short when the register sent nothing for the day", () => {
    useLotterySheet.mockReturnValue({ ...answer, data: {
      ...SHEET, over_short_cents: null,
      rows: ROWS.map((r) => ({ ...r, register_cents: null, own_cents: null, over_short_cents: null })),
    } });
    renderSheet();
    expect(screen.getByText("Lottery over / short").parentElement!).toHaveTextContent("—");
  });

  it("is view only on a day whose Daily book is locked", () => {
    useLotterySheet.mockReturnValue({ ...answer, data: { ...SHEET, is_locked: true } });
    renderSheet();
    expect(screen.getByLabelText("Net online sales")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  });

  it("clears a day after asking", async () => {
    clearLotterySheet.mockResolvedValue({ ...SHEET, saved: false });
    renderSheet();
    await userEvent.click(screen.getByRole("button", { name: "Clear this day" }));
    expect(clearLotterySheet).not.toHaveBeenCalled();
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Clear this day" }));
    await waitFor(() => expect(clearLotterySheet).toHaveBeenCalledTimes(1));
  });

  it("has no Save without lottery.create", () => {
    setCurrentIdentity({ ...TEST_ADMIN, role: "employee", permissions: ["lottery.read"] });
    renderSheet();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Net online sales")).toBeDisabled();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    renderSheet();
    expect(screen.getByText("Saldo")).toBeInTheDocument();
    expect(within(document.body).getByText("Sobrante / faltante de lotería")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["lot."])).toEqual([]);
  });

  it("sends nothing when what was typed is what was saved", async () => {
    const user = userEvent.setup();
    renderSheet();
    const box = screen.getByLabelText("Register's scratch-off sales (for settlements)");
    await user.clear(box);
    await user.type(box, "0{Enter}");
    await user.tab();
    await waitFor(() => expect(box).toHaveValue("300.00"));
    expect(saveLotterySheet).not.toHaveBeenCalled();
  });
});
