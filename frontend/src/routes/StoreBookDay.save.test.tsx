import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import StoreBookDay from "./StoreBookDay";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";

// Saving the store daily book, box by box (audit, 2026-12-23):
//   - a figure the server refuses holds back nobody else's;
//   - a save that never reached the server goes again with the next;
//   - a day is locked only once what is typed is saved;
//   - a minus stays a minus.

const DAY = "2026-09-14";
const fetchDay = vi.fn();
const updateStoreBookDay = vi.fn();
const setStoreBookLock = vi.fn();
const restoreStoreBookField = vi.fn();

vi.mock("../api/storebook", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/storebook")>()),
  useStoreBookDay: (day: string) => useQuery({
    queryKey: ["storebook", "day", 1, day], queryFn: () => fetchDay(day),
  }),
  updateStoreBookDay: (...a: unknown[]) => updateStoreBookDay(...a),
  setStoreBookLock: (...a: unknown[]) => setStoreBookLock(...a),
  restoreStoreBookField: (...a: unknown[]) => restoreStoreBookField(...a),
}));

const LAYOUT = [
  { column: "sales", label: "In", sections: [
    { key: "sales", label: "Sales", fields: [
      { key: "taxable_sales", label: "Taxable" },
      { key: "lottery_sales", label: "Lottery sales" },
    ] },
  ] },
  { column: "tenders", label: "Out", sections: [
    { key: "closing_cash", label: "Closing cash", fields: [
      { key: "closing_cash", label: "Closing cash" },
    ] },
  ] },
];

function sheet(values: Record<string, number> = {}, over: Record<string, unknown> = {}) {
  return {
    store_id: 1, entry_date: DAY,
    values: { taxable_sales: 0, lottery_sales: 0, closing_cash: 0, ...values },
    counts: {}, originals: {}, typed_zeros: [], notes: "", layout: LAYOUT, is_locked: false,
    locked_at: null, updated_at: null, register_day: null, previous_closing: null,
    totals: { sales_cents: 0, tenders_cents: 0, deposit_cents: 0, over_short_cents: 0 },
    ...over,
  };
}
const refuse = () => new ApiError(422, "That figure is too big.", null);
/** The figures of each save, in order. */
const sent = () => updateStoreBookDay.mock.calls.map(
  (c) => (c[1] as { values: Record<string, number> }).values);

async function type(label: string, text: string) {
  const box = screen.getByLabelText(label);
  await userEvent.clear(box);
  await userEvent.type(box, text);
  await userEvent.tab();
}

async function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[`/store-book/day?date=${DAY}`]}>
          <StoreBookDay />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
  await screen.findByLabelText("Taxable");
}

async function lock() {
  await userEvent.click(screen.getByRole("button", { name: "Lock day" }));
  await userEvent.click(screen.getAllByRole("button", { name: "Lock day" }).at(-1)!);
}

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  fetchDay.mockReset().mockResolvedValue(sheet());
  updateStoreBookDay.mockReset().mockImplementation(
    (_day: string, body: { values: Record<string, number> }) =>
      Promise.resolve(sheet(body.values)));
  setStoreBookLock.mockReset().mockResolvedValue(sheet({}, { is_locked: true }));
});

describe("Store daily book: saving", () => {
  it("a refused box does not hold back the next one", async () => {
    updateStoreBookDay.mockRejectedValueOnce(refuse());
    await renderPage();
    await type("Taxable", "999999999");
    await waitFor(() => expect(sent()).toHaveLength(1));
    await type("Lottery sales", "40");
    await waitFor(() => expect(sent()).toHaveLength(2));
    expect(sent()[1]).toEqual({ lottery_sales: 4_000 });
  });

  it("a save that never arrived goes again with the next box", async () => {
    updateStoreBookDay.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await renderPage();
    await type("Taxable", "25");
    await waitFor(() => expect(sent()).toHaveLength(1));
    await type("Lottery sales", "40");
    await waitFor(() => expect(sent()).toHaveLength(2));
    expect(sent()[1]).toEqual({ taxable_sales: 2_500, lottery_sales: 4_000 });
  });

  it("one bad figure from an earlier try holds back no other", async () => {
    // The connection drops for two boxes; the first of them is then
    // refused with everything it is sent with.
    updateStoreBookDay
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockImplementation((_d: string, body: { values: Record<string, number> }) => (
        "taxable_sales" in body.values
          ? Promise.reject(refuse()) : Promise.resolve(sheet(body.values))));
    await renderPage();
    await type("Taxable", "999999999");
    await type("Lottery sales", "40");
    await waitFor(() => expect(sent()).toHaveLength(2));
    await type("Closing cash", "7");
    await waitFor(() => expect(sent()).toContainEqual({ lottery_sales: 4_000 }));
    expect(sent()).toContainEqual({ closing_cash: 700 });
    expect(await screen.findByText("Not saved")).toBeInTheDocument();
  });

  it("a save that fails after the next day opened says which day", async () => {
    let fail: (err: Error) => void = () => {};
    updateStoreBookDay.mockImplementationOnce(() => new Promise((_ok, no) => { fail = no; }));
    fetchDay.mockImplementation((d: string) => Promise.resolve(sheet({}, { entry_date: d })));
    await renderPage();
    await type("Taxable", "25");
    await waitFor(() => expect(sent()).toHaveLength(1));
    await userEvent.click(screen.getByRole("button", { name: "Next day" }));
    await waitFor(() => expect(fetchDay).toHaveBeenLastCalledWith("2026-09-15"));
    await screen.findByLabelText("Taxable");
    fail(refuse());
    expect(await screen.findByText(/Sep 14, 2026 was not saved: That figure is too big/))
      .toBeInTheDocument();
    // The day on screen is not the one that failed.
    expect(screen.queryByText("Not saved")).not.toBeInTheDocument();
  });

  it("Use clears Not saved, and a Use that failed keeps the figure to send", async () => {
    fetchDay.mockResolvedValue(sheet({ taxable_sales: 100 }, {
      originals: { taxable_sales: 5_000 },
      register_day: {
        has_data: true, ready: true, pending: false, problem: "",
        period_start: null, period_end: null, received_at: null,
        unmapped: [], unplaced: [], department_split: {}, period_count: 1,
        sales_check: null, card_brands: [], chevron_rewards_cents: 0,
        lines: ["taxable_sales"],
      },
    }));
    updateStoreBookDay.mockRejectedValueOnce(refuse());
    restoreStoreBookField
      .mockReset()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValue(sheet({ taxable_sales: 5_000 }));
    await renderPage();
    await type("Taxable", "999999999");
    expect(await screen.findByText("Not saved")).toBeInTheDocument();
    const use = () => screen.getByRole("button", { name: /^Use/ });
    await userEvent.click(use());
    await waitFor(() => expect(restoreStoreBookField).toHaveBeenCalledTimes(1));
    expect(screen.getByText("Not saved")).toBeInTheDocument();
    await userEvent.click(use());
    await waitFor(() => expect(screen.queryByText("Not saved")).not.toBeInTheDocument());
    expect(screen.getByLabelText("Taxable")).toHaveValue("50.00");
  });

  it("does not lock a day whose figure could not be saved", async () => {
    updateStoreBookDay.mockRejectedValue(refuse());
    await renderPage();
    await type("Taxable", "999999999");
    await waitFor(() => expect(sent().length).toBeGreaterThan(0));
    const before = sent().length;
    await lock();
    await waitFor(() => expect(sent().length).toBeGreaterThan(before));
    expect(setStoreBookLock).not.toHaveBeenCalled();
  });

  it("locks once what was typed is saved", async () => {
    updateStoreBookDay.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await renderPage();
    await type("Taxable", "25");
    await waitFor(() => expect(sent()).toHaveLength(1));
    await lock();
    await waitFor(() => expect(setStoreBookLock).toHaveBeenCalledWith(DAY, true));
    expect(sent().at(-1)).toEqual({ taxable_sales: 2_500 });
  });

  it("keeps a minus", async () => {
    await renderPage();
    await type("Taxable", "-12.50");
    await waitFor(() => expect(sent()).toEqual([{ taxable_sales: -1_250 }]));
  });

  it("expects the cash that also covers the lottery's over / short", async () => {
    // In $100, out $0: $100 should be there. The lottery is $2 over, so
    // $98 brings the day to nothing over or short.
    fetchDay.mockResolvedValue(sheet(
      { taxable_sales: 10_000 }, { lottery_over_short_cents: 200 }));
    await renderPage();
    expect(screen.getByText("Expected $98.00")).toBeInTheDocument();
  });
});

describe("Store daily book: a day not on the sheet yet", () => {
  it("does not say the register had $0.00", async () => {
    setCurrentIdentity({ ...TEST_ADMIN, role: "employee", permissions: ["day_close.read"] });
    fetchDay.mockResolvedValue(sheet({}, { register_day: {
      has_data: true, ready: true, pending: true, problem: "",
      period_start: null, period_end: null, received_at: null,
      unmapped: [], unplaced: [], department_split: {}, period_count: 1,
      sales_check: null, card_brands: [], chevron_rewards_cents: 0,
      lines: ["taxable_sales", "lottery_sales"],
    } }));
    await renderPage();
    expect(screen.queryByText("Register $0.00")).not.toBeInTheDocument();
  });
});

// The scout, 2026-12-23: two saves on their way at once, and what a
// person loses by leaving.
describe("Store daily book: one save after another", () => {
  function held() {
    let settle!: { ok: () => void; no: (err: unknown) => void };
    const answer = (values: Record<string, number>) => new Promise((resolve, reject) => {
      settle = { ok: () => resolve(sheet(values)), no: reject };
    });
    return { answer, ok: () => settle.ok(), no: (err: unknown) => settle.no(err) };
  }

  it("the next box waits for the save before it", async () => {
    const first = held();
    updateStoreBookDay.mockImplementationOnce(() => first.answer({ taxable_sales: 2_500 }));
    await renderPage();
    await type("Taxable", "25");
    await type("Lottery sales", "40");
    expect(sent()).toEqual([{ taxable_sales: 2_500 }]);
    first.ok();
    await waitFor(() => expect(sent()).toHaveLength(2));
    expect(sent()[1]).toEqual({ lottery_sales: 4_000 });
  });

  it("a figure corrected during a second try is the one that stays", async () => {
    const second = held();
    updateStoreBookDay
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockImplementationOnce(() => second.answer({}));
    await renderPage();
    await type("Taxable", "25");
    await waitFor(() => expect(sent()).toHaveLength(1));
    await type("Lottery sales", "40");
    await waitFor(() => expect(sent()).toHaveLength(2));
    await type("Taxable", "30");
    second.no(refuse());
    await waitFor(() => expect(sent()).toHaveLength(5));
    expect(sent().slice(2)).toEqual([
      { lottery_sales: 4_000 }, { taxable_sales: 2_500 }, { taxable_sales: 3_000 },
    ]);
    expect(screen.getByLabelText("Taxable")).toHaveValue("30.00");
  });

  it("asks before a day with an unsaved figure is left", async () => {
    updateStoreBookDay.mockRejectedValue(refuse());
    await renderPage();
    await type("Taxable", "999999999");
    await screen.findByText("Not saved");
    await userEvent.click(screen.getByRole("button", { name: "Next day" }));
    await userEvent.click(await screen.findByRole("button", { name: "Keep editing" }));
    expect(fetchDay).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Next day" }));
    await userEvent.click(await screen.findByRole("button", { name: "Leave" }));
    await waitFor(() => expect(fetchDay).toHaveBeenLastCalledWith("2026-09-15"));
  });

  it("leaves without asking once the second try saved it", async () => {
    updateStoreBookDay.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await renderPage();
    await type("Taxable", "25");
    await screen.findByText("Not saved");
    await userEvent.click(screen.getByRole("button", { name: "Next day" }));
    await waitFor(() => expect(fetchDay).toHaveBeenLastCalledWith("2026-09-15"));
    expect(sent()).toEqual([{ taxable_sales: 2_500 }, { taxable_sales: 2_500 }]);
  });

  it("shows what the day was locked with when somebody locked it meanwhile", async () => {
    updateStoreBookDay.mockRejectedValue(new ApiError(409, "This day is locked.", null));
    await renderPage();
    fetchDay.mockResolvedValue(sheet({ taxable_sales: 1_000 }, { is_locked: true }));
    await type("Taxable", "25");
    await waitFor(() => expect(screen.getByLabelText("Taxable")).toHaveValue("10.00"));
    expect(screen.getByLabelText("Taxable")).toBeDisabled();
    expect(screen.queryByText("Not saved")).toBeNull();
  });

  it("a figure still waiting is sent after a quick look at another day", async () => {
    const first = held();
    updateStoreBookDay.mockImplementationOnce(() => first.answer({ taxable_sales: 2_500 }));
    fetchDay.mockImplementation((day: string) => Promise.resolve(
      { ...sheet(), entry_date: day }));
    await renderPage();
    await type("Taxable", "25");
    await type("Lottery sales", "40");
    await userEvent.click(screen.getByRole("button", { name: "Next day" }));
    await waitFor(() => expect(screen.getByLabelText("Taxable")).toHaveValue(""));
    await userEvent.click(screen.getByRole("button", { name: "Previous day" }));
    first.ok();
    await waitFor(() => expect(sent()).toHaveLength(2));
    expect(updateStoreBookDay.mock.calls[1]).toEqual(
      [DAY, { values: { lottery_sales: 4_000 } }]);
  });
});
