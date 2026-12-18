import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import EditDailyBook from "./EditDailyBook";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import type { MTBreakdownRow, MTServiceRow } from "../api/dailybook";

// The In column's Services box (was "Money transfer"):
//   - Closed, it shows the day's total and one breakdown pill per
//     tab (Money transfer, Bill payments, Top-ups, Recharges, Money
//     orders), zero ones faded.
//   - Open, it has a tab per service: Money transfer (amount / fees /
//     federal tax / commission), Bill payments, Top-ups, Recharges and
//     Money orders (amount / fee per company — money orders only for
//     the companies that sell them), and a By company table adding
//     each company's transfers and services.
//   - A day with money orders from before they were per company shows
//     them under "Earlier entries" on the Money orders tab, still
//     counted and editable.
//   - Save sends transfers and every non-zero service line, then
//     saves the day's form so an earlier money order fee is kept.
//   - A locked day can be read but not changed.
//   - Each company's Money transfer row has Debit card and Payouts:
//     both come OFF its total (no cash came in / cash went out), so
//     the total is the cash its drop is checked against.

const DAY = "2026-10-06";

const useDailyReport = vi.fn();
const useMTBreakdown = vi.fn();
const replaceMTBreakdown = vi.fn();
const updateDailyReport = vi.fn();
const createLineItem = vi.fn();
const useLineItems = vi.fn();

vi.mock("../api/dailybook", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/dailybook")>();
  return {
    ...real,
    useDailyReport: () => useDailyReport(),
    useLineItems: () => useLineItems(),
    useMTBreakdown: () => useMTBreakdown(),
    useOpenSettlements: () => NOTHING_OPEN,
    replaceMTBreakdown: (...a: unknown[]) => replaceMTBreakdown(...a),
    updateDailyReport: (...a: unknown[]) => updateDailyReport(...a),
    createLineItem: (...a: unknown[]) => createLineItem(...a),
  };
});

vi.mock("../api/account", () => ({
  useStoreInfo: () => STORE_INFO,
  useSessionStatus: () => SESSION,
}));

// Stable objects: the page syncs local drafts from these in effects.
const LINES = { data: { items: [] } };
const MONEY_ORDER_LINES = {
  data: {
    items: [{
      id: 7, kind: "money_order", at_time: "10:15", amount: 300, note: "MO #1",
      return_check_id: null, expects_settlement: false, settle_by: null,
      settled: 0, settles_item_id: null,
    }],
  },
};
const NOTHING_OPEN = { data: [], isError: false };
const STORE_INFO = { data: { store: { sales_tax_rate: 0 } } };
const SESSION = { data: undefined };

function savedDay(fields: Record<string, unknown>) {
  const report = new Proxy(
    { locked: false, notes: "", report_date: DAY, ...fields },
    { get: (t, k) => (k in t ? t[k as keyof typeof t] : 0) },
  );
  return { data: report, isLoading: false, isFetching: false };
}

const mtRow = (company: string, saved: Partial<MTBreakdownRow> = {}): MTBreakdownRow => {
  const r = {
    company, saved_amount: 0, saved_fees: 0, saved_federal_tax: 0,
    saved_commission: 0, auto_amount: 0, auto_fees: 0, auto_federal_tax: 0,
    auto_commission: 0, auto_count: 0, auto_total: 0, ...saved,
  };
  return {
    ...r,
    saved_total: r.saved_amount + r.saved_fees + r.saved_federal_tax + r.saved_commission
      - (r.saved_debit_card ?? 0) - (r.saved_payouts ?? 0),
  };
};

function breakdown(
  rows: MTBreakdownRow[], services: MTServiceRow[] = [],
  moneyOrderCompanies: string[] = rows.map((r) => r.company),
) {
  return {
    data: {
      rows, services, saved_total: 0, auto_total: 0,
      money_order_companies: moneyOrderCompanies,
    },
    isLoading: false, isFetching: false,
  };
}

/** The tile's breakdown pill for one part. */
const part = (label: string) => within(box()).getByText(label);

const MAXI_TRANSFERS = { saved_amount: 800, saved_fees: 40, saved_federal_tax: 8 };
const MAXI_BILL: MTServiceRow = {
  company: "Maxi", service: "bill_payment", amount: 120, fees: 3,
};
const NO_SERVICES = breakdown([mtRow("Intermex"), mtRow("Maxi", MAXI_TRANSFERS)]);
const WITH_BILL = breakdown(
  [mtRow("Intermex"), mtRow("Maxi", MAXI_TRANSFERS)], [MAXI_BILL],
);

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/daily/edit?date=${DAY}`]}>
        <EditDailyBook />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const box = () => screen.getByRole("button", { name: /^Services/ });

async function openBox() {
  renderPage();
  await userEvent.click(box());
  return screen.getByRole("dialog");
}

function rowOf(dialog: HTMLElement, company: string, tableIndex = 0) {
  const table = within(dialog).getAllByRole("table")[tableIndex];
  return within(table).getByText(company).closest("tr") as HTMLElement;
}

async function typeInto(input: HTMLElement, value: string) {
  await userEvent.clear(input);
  await userEvent.type(input, value);
}

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  replaceMTBreakdown.mockReset().mockResolvedValue({});
  updateDailyReport.mockReset().mockResolvedValue({});
  createLineItem.mockReset().mockResolvedValue({});
  useLineItems.mockReturnValue(LINES);
  useDailyReport.mockReturnValue(savedDay({ money_transfer: 848 }));
  useMTBreakdown.mockReturnValue(NO_SERVICES);
});

describe("EditDailyBook — Services box", () => {
  it("replaces the Money transfer box", () => {
    renderPage();
    expect(box()).toHaveTextContent("$848.00");
    expect(part("Money transfer")).toHaveTextContent("$848.00");
    for (const label of ["Bill payments", "Top-ups", "Recharges", "Money orders"]) {
      expect(part(label)).toHaveAttribute("data-zero");
    }
    expect(screen.queryByRole("button", { name: /^Money transfer/ }))
      .not.toBeInTheDocument();
  });

  it("splits the closed total when services are saved", () => {
    useDailyReport.mockReturnValue(savedDay({ money_transfer: 971 }));
    useMTBreakdown.mockReturnValue(WITH_BILL);
    renderPage();
    expect(box()).toHaveTextContent("$971.00");
    expect(part("Money transfer")).toHaveTextContent("$848.00");
    expect(part("Bill payments")).toHaveTextContent("$123.00");
    expect(part("Bill payments")).not.toHaveAttribute("data-zero");
  });

  it("has a tab for each service", async () => {
    const dialog = await openBox();
    const tabs = within(dialog).getAllByRole("tab").map((t) => t.textContent);
    expect(tabs).toEqual([
      "Money transfer · $848.00", "Bill payments · $0.00",
      "Top-ups · $0.00", "Recharges · $0.00", "Money orders · $0.00",
    ]);
    expect(within(dialog).getByText("Federal tax")).toBeInTheDocument();
  });

  it("enters a bill payment and saves it with the transfers", async () => {
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Bill payments/ }));
    expect(within(dialog).queryByText("Federal tax")).not.toBeInTheDocument();
    const [amount, fee] = within(rowOf(dialog, "Maxi")).getAllByRole("textbox");
    await typeInto(amount, "120");
    await typeInto(fee, "3");

    // Maxi's company total is its transfers plus the bill payment.
    expect(rowOf(dialog, "Maxi", 1)).toHaveTextContent("$971.00");
    expect(within(dialog).getByRole("tab", { name: /^Bill payments/ }))
      .toHaveTextContent("$123.00");
    expect(within(dialog).getByText(/Grand total/)).toHaveTextContent("$971.00");

    await userEvent.click(within(dialog).getByRole("button", { name: /Save services/ }));
    await waitFor(() => expect(replaceMTBreakdown).toHaveBeenCalled());
    const [storeId, date, rows, services] = replaceMTBreakdown.mock.calls[0];
    expect([storeId, date]).toEqual([TEST_ADMIN.store_id, DAY]);
    expect(rows).toEqual([
      { company: "Intermex", amount: 0, fees: 0, federal_tax: 0, commission: 0,
        debit_card: 0, payouts: 0 },
      { company: "Maxi", amount: 800, fees: 40, federal_tax: 8, commission: 0,
        debit_card: 0, payouts: 0 },
    ]);
    expect(services).toEqual([MAXI_BILL]);
    // The day's form is saved too (it carries the money order fee).
    await waitFor(() => expect(updateDailyReport).toHaveBeenCalled());
  });

  it("keeps recharges separate from top-ups", async () => {
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Recharges/ }));
    await typeInto(within(rowOf(dialog, "Intermex")).getAllByRole("textbox")[0], "25");
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Top-ups/ }));
    expect(within(rowOf(dialog, "Intermex")).getAllByRole("textbox")[0]).toHaveValue("");
    await userEvent.click(within(dialog).getByRole("button", { name: /Save services/ }));
    await waitFor(() => expect(replaceMTBreakdown).toHaveBeenCalled());
    expect(replaceMTBreakdown.mock.calls[0][3]).toEqual([
      { company: "Intermex", service: "recharge", amount: 25, fees: 0 },
    ]);
  });

  it("loads saved services and can clear them", async () => {
    useMTBreakdown.mockReturnValue(WITH_BILL);
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Bill payments/ }));
    const [amount, fee] = within(rowOf(dialog, "Maxi")).getAllByRole("textbox");
    expect(amount).toHaveValue("120.00");
    await userEvent.clear(amount);
    await userEvent.clear(fee);
    await userEvent.click(within(dialog).getByRole("button", { name: /Save services/ }));
    await waitFor(() => expect(replaceMTBreakdown).toHaveBeenCalled());
    expect(replaceMTBreakdown.mock.calls[0][3]).toEqual([]);
  });

  it("shows the save error and stays open", async () => {
    replaceMTBreakdown.mockRejectedValue(new Error("boom"));
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("button", { name: /Save services/ }));
    expect(await within(dialog).findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("can be read but not changed on a locked day", async () => {
    useDailyReport.mockReturnValue(savedDay({
      money_transfer: 971, locked: true, locked_at: `${DAY}T20:00:00`,
    }));
    useMTBreakdown.mockReturnValue(WITH_BILL);
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Bill payments/ }));
    for (const input of within(rowOf(dialog, "Maxi")).getAllByRole("textbox")) {
      expect(input).toBeDisabled();
    }
    expect(within(dialog).getByRole("button", { name: /Save services/ })).toBeDisabled();
    expect(replaceMTBreakdown).not.toHaveBeenCalled();
  });

  it("enters money orders per company and saves them as a service", async () => {
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Money orders/ }));
    // Same table as the other services; no free-form entry list.
    expect(within(dialog).queryByRole("button", { name: /\+ Add/ })).not.toBeInTheDocument();
    const [amount, fee] = within(rowOf(dialog, "Intermex")).getAllByRole("textbox");
    await typeInto(amount, "400");
    await typeInto(fee, "6");
    expect(within(dialog).getByRole("tab", { name: /^Money orders/ }))
      .toHaveTextContent("$406.00");
    // Counts in Intermex's own total, like any service.
    expect(rowOf(dialog, "Intermex", 1)).toHaveTextContent("$406.00");

    await userEvent.click(within(dialog).getByRole("button", { name: /Save services/ }));
    await waitFor(() => expect(replaceMTBreakdown).toHaveBeenCalled());
    expect(replaceMTBreakdown.mock.calls[0][3]).toEqual([
      { company: "Intermex", service: "money_order", amount: 400, fees: 6 },
    ]);
  });

  it("takes how many money orders were sold and saves the count", async () => {
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Money orders/ }));
    const row = rowOf(dialog, "Intermex");
    const [amount, fee] = within(row).getAllByRole("textbox");
    await typeInto(amount, "400");
    await typeInto(fee, "8");
    await userEvent.type(
      within(row).getByRole("spinbutton", { name: "Intermex money orders sold" }), "4",
    );
    // A count is not money: the tab and the company total do not move.
    expect(within(dialog).getByRole("tab", { name: /^Money orders/ }))
      .toHaveTextContent("$408.00");

    await userEvent.click(within(dialog).getByRole("button", { name: /Save services/ }));
    await waitFor(() => expect(replaceMTBreakdown).toHaveBeenCalled());
    expect(replaceMTBreakdown.mock.calls[0][3]).toEqual([
      { company: "Intermex", service: "money_order", amount: 400, fees: 8, count: 4 },
    ]);
  });

  it("shows a saved count, and no count column on the other services", async () => {
    useMTBreakdown.mockReturnValue(breakdown(
      [mtRow("Intermex")],
      [{ company: "Intermex", service: "money_order", amount: 200, fees: 4, count: 2 }],
      ["Intermex"],
    ));
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Money orders/ }));
    expect(within(dialog).getByRole("spinbutton", { name: "Intermex money orders sold" }))
      .toHaveValue(2);
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Bill payments/ }));
    expect(within(dialog).queryByRole("spinbutton")).not.toBeInTheDocument();
  });

  it("lists only the companies that sell money orders", async () => {
    useMTBreakdown.mockReturnValue(breakdown(
      [mtRow("Intermex"), mtRow("Maxi", MAXI_TRANSFERS)], [], ["Intermex"],
    ));
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Money orders/ }));
    const table = within(dialog).getAllByRole("table")[0];
    expect(within(table).getByText("Intermex")).toBeInTheDocument();
    expect(within(table).queryByText("Maxi")).not.toBeInTheDocument();
    // Other services still list every company.
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Bill payments/ }));
    expect(within(within(dialog).getAllByRole("table")[0]).getByText("Maxi"))
      .toBeInTheDocument();
  });

  it("keeps a switched-off company's saved money orders on the tab", async () => {
    const maxiMo: MTServiceRow = {
      company: "Maxi", service: "money_order", amount: 170, fees: 4,
    };
    useMTBreakdown.mockReturnValue(breakdown(
      [mtRow("Intermex"), mtRow("Maxi")], [maxiMo], ["Intermex"],
    ));
    renderPage();
    expect(part("Money orders")).toHaveTextContent("$174.00");
    await userEvent.click(box());
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Money orders/ }));
    expect(within(rowOf(dialog, "Maxi")).getAllByRole("textbox")[0]).toHaveValue("170.00");
  });

  // Settings → Money services → a company → What it handles
  // (2026-12-14): each tab lists the companies that handle it, plus
  // any company with figures that day; the save sends what it always
  // sent, so nothing saved is dropped.
  const withServices = (
    rows: MTBreakdownRow[], services: MTServiceRow[],
    lists: Record<string, string[]>,
  ) => {
    const b = breakdown(rows, services);
    return { ...b, data: { ...b.data, service_companies: lists } };
  };

  it("lists on each tab only the companies that handle it", async () => {
    useMTBreakdown.mockReturnValue(withServices(
      [mtRow("Intermex"), mtRow("Maxi"), mtRow("Ria")], [],
      {
        transfer: ["Intermex", "Maxi"], bill_payment: ["Ria"],
        top_up: ["Intermex", "Maxi", "Ria"], recharge: [], money_order: ["Intermex"],
      },
    ));
    const dialog = await openBox();
    const shown = () => within(within(dialog).getAllByRole("table")[0])
      .queryAllByText(/(Intermex|Maxi|Ria)$/).map((el) => el.textContent?.replace(/^•\s*/, ""));
    expect(shown()).toEqual(["Intermex", "Maxi"]);
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Bill payments/ }));
    expect(shown()).toEqual(["Ria"]);
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Top-ups/ }));
    expect(shown()).toEqual(["Intermex", "Maxi", "Ria"]);
    // By company still totals every company.
    expect(rowOf(dialog, "Ria", 1)).toBeInTheDocument();
  });

  it("keeps a company with figures that day on a tab it no longer handles", async () => {
    const riaTopUp: MTServiceRow = { company: "Ria", service: "top_up", amount: 40, fees: 2 };
    useMTBreakdown.mockReturnValue(withServices(
      [mtRow("Intermex"), mtRow("Ria", { saved_amount: 100 })], [riaTopUp],
      { transfer: ["Intermex"], top_up: ["Intermex"], bill_payment: [], recharge: [], money_order: [] },
    ));
    const dialog = await openBox();
    // Transfers saved for Ria: still on the Money transfer tab.
    expect(rowOf(dialog, "Ria")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Top-ups/ }));
    expect(within(rowOf(dialog, "Ria")).getAllByRole("textbox")[0]).toHaveValue("40.00");
    await userEvent.click(within(dialog).getByRole("button", { name: /Save services/ }));
    await waitFor(() => expect(replaceMTBreakdown).toHaveBeenCalled());
    const [, , rows, services] = replaceMTBreakdown.mock.calls[0];
    // Every row is sent as before, and the saved top-up is kept.
    expect(rows.map((r: { company: string }) => r.company)).toEqual(["Intermex", "Ria"]);
    expect(services).toEqual([riaTopUp]);
  });

  it("hides an empty company from the Money transfer tab but still sends its row", async () => {
    useMTBreakdown.mockReturnValue(withServices(
      [mtRow("Intermex"), mtRow("BillCo")], [],
      { transfer: ["Intermex"], bill_payment: ["Intermex", "BillCo"], top_up: [], recharge: [], money_order: [] },
    ));
    const dialog = await openBox();
    const first = within(dialog).getAllByRole("table")[0];
    expect(within(first).queryByText("BillCo")).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: /Save services/ }));
    await waitFor(() => expect(replaceMTBreakdown).toHaveBeenCalled());
    expect(replaceMTBreakdown.mock.calls[0][2].map((r: { company: string }) => r.company))
      .toEqual(["Intermex", "BillCo"]);
  });

  it("says where to switch money orders on when no company sells them", async () => {
    useMTBreakdown.mockReturnValue(breakdown([mtRow("Intermex")], [], []));
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Money orders/ }));
    expect(dialog).toHaveTextContent("No company sells money orders");
    expect(within(dialog).queryByRole("table")).not.toBeInTheDocument();
  });

  it("keeps an earlier day's money order entries and fee", async () => {
    useDailyReport.mockReturnValue(savedDay({
      money_transfer: 848, money_order: 300, money_order_fees: 4,
    }));
    useLineItems.mockReturnValue(MONEY_ORDER_LINES);
    renderPage();
    // The tile still adds them to the transfers.
    expect(box()).toHaveTextContent("$1,152.00");
    expect(part("Money orders")).toHaveTextContent("$304.00");
    expect(screen.queryByRole("button", { name: /^Money order/ })).not.toBeInTheDocument();

    await userEvent.click(box());
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Money orders/ }));
    expect(within(dialog).getByText(/Earlier entries/)).toBeInTheDocument();
    expect(within(dialog).getByText("MO #1")).toBeInTheDocument();
    // Editable, but nothing new is added there.
    expect(within(dialog).queryByRole("button", { name: /\+ Add/ })).not.toBeInTheDocument();
    const fee = within(dialog).getByLabelText(/^Money order fees/);
    expect(fee).toHaveValue("4.00");
    await typeInto(fee, "6");
    expect(within(dialog).getByRole("tab", { name: /^Money orders/ }))
      .toHaveTextContent("$306.00");
    expect(within(dialog).getByText(/Grand total/)).toHaveTextContent("$1,154.00");

    await userEvent.click(within(dialog).getByRole("button", { name: /Save services/ }));
    await waitFor(() => expect(updateDailyReport).toHaveBeenCalled());
    expect(updateDailyReport.mock.calls[0].at(-1)).toMatchObject({ money_order_fees: 6 });
  });

  it("shows no Earlier entries on a day without them", async () => {
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Money orders/ }));
    expect(within(dialog).queryByText(/Earlier entries/)).not.toBeInTheDocument();
    expect(within(dialog).queryByLabelText(/^Money order fees/)).not.toBeInTheDocument();
  });

  it("takes debit card and payouts off the company's cash and saves them", async () => {
    const dialog = await openBox();
    expect(within(dialog).getByText(/Debit card/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Payouts/)).toBeInTheDocument();
    await typeInto(within(dialog).getByLabelText("Maxi debit card"), "100");
    await typeInto(within(dialog).getByLabelText("Maxi payouts"), "250");

    // 848 taken in − 100 by card − 250 paid out = 498 cash.
    expect(rowOf(dialog, "Maxi")).toHaveTextContent("$498.00");
    expect(rowOf(dialog, "Maxi", 1)).toHaveTextContent("$498.00");
    expect(within(dialog).getByRole("tab", { name: /^Money transfer/ }))
      .toHaveTextContent("$498.00");
    expect(within(dialog).getByText(/Grand total/)).toHaveTextContent("$498.00");

    await userEvent.click(within(dialog).getByRole("button", { name: /Save services/ }));
    await waitFor(() => expect(replaceMTBreakdown).toHaveBeenCalled());
    expect(replaceMTBreakdown.mock.calls[0][2][1]).toEqual({
      company: "Maxi", amount: 800, fees: 40, federal_tax: 8, commission: 0,
      debit_card: 100, payouts: 250,
    });
  });

  it("loads saved debit card and payouts, and the closed box shows the cash", async () => {
    useDailyReport.mockReturnValue(savedDay({ money_transfer: 498 }));
    useMTBreakdown.mockReturnValue(breakdown([
      mtRow("Intermex"),
      mtRow("Maxi", { ...MAXI_TRANSFERS, saved_debit_card: 100, saved_payouts: 250 }),
    ]));
    renderPage();
    expect(box()).toHaveTextContent("$498.00");
    expect(part("Money transfer")).toHaveTextContent("$498.00");
    await userEvent.click(box());
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByLabelText("Maxi debit card")).toHaveValue("100.00");
    expect(within(dialog).getByLabelText("Maxi payouts")).toHaveValue("250.00");
  });

  it("reads a company whose payouts beat its sends as a negative", async () => {
    const dialog = await openBox();
    await typeInto(within(dialog).getByLabelText("Intermex payouts"), "300");
    expect(rowOf(dialog, "Intermex")).toHaveTextContent("-$300.00");
  });

  it("can't change debit card or payouts on a locked day", async () => {
    useDailyReport.mockReturnValue(savedDay({
      money_transfer: 498, locked: true, locked_at: `${DAY}T20:00:00`,
    }));
    useMTBreakdown.mockReturnValue(breakdown([
      mtRow("Maxi", { ...MAXI_TRANSFERS, saved_debit_card: 100, saved_payouts: 250 }),
    ]));
    const dialog = await openBox();
    expect(within(dialog).getByLabelText("Maxi debit card")).toBeDisabled();
    expect(within(dialog).getByLabelText("Maxi payouts")).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: /Save services/ })).toBeDisabled();
  });
});
