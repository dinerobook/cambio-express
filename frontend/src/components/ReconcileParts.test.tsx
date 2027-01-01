import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AnswerCell, ExpectedTable, NextStep, RowPanel } from "./ReconcileParts";
import { ToastProvider } from "./ui";
import { answerCsv } from "../lib/reconcile";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import type { BankTransactionRow } from "../api/bankSync";
import type { AchPullRow } from "../api/batches";

// The Reconcile page's parts only show what the server decided: one
// answer per bank row, the reason a person is still needed, and the
// Expected list (BankSync INVARIANTS "One engine").

const useReconcileExpected = vi.fn();
const hasPermission = vi.fn(() => true);

vi.mock("../api/bankSync", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/bankSync")>();
  return { ...real, useReconcileExpected: (...a: unknown[]) => useReconcileExpected(...a) };
});
vi.mock("../lib/permissions", async (importOriginal) => {
  const real = await importOriginal<typeof import("../lib/permissions")>();
  return { ...real, hasPermission: (...a: unknown[]) => hasPermission(...(a as [])) };
});
vi.mock("../routes/BankMatching", () => ({
  BooksCell: () => <span>books cell</span>,
}));
vi.mock("./BankCategoryCell", () => ({
  BankCategoryCell: () => <span>category picker</span>,
}));
vi.mock("./AchAutoReconcile", () => ({
  AchPullModal: ({ row }: { row: { company: string } }) => (
    <div role="dialog">pull of {row.company}</div>
  ),
  AchPullByKey: (p: { scheduleId: number; scheduledOn: string; changeDays?: boolean }) => (
    <div role="dialog">{`pull ${p.scheduleId} ${p.scheduledOn}${p.changeDays ? " days" : ""}`}</div>
  ),
}));
const changeAchDays = vi.fn();
vi.mock("../api/batches", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/batches")>();
  return { ...real, changeAchDays: (...a: unknown[]) => changeAchDays(...a) };
});

const PULL = {
  company: "Intermex", scheduled_on: "2026-12-14", schedule_id: 3,
  expected_cents: 120_000, state: "review", stream: "sends",
};

function row(extra: Partial<BankTransactionRow>): BankTransactionRow {
  return {
    id: 1, posted_at: "2026-12-14T10:00:00", description: "INTERMEX ACH",
    account_id: 1, account_label: "MSB", category_slug: "", amount: -1250,
    amount_cents: -125_000, booked_on: null, ...extra,
  } as BankTransactionRow;
}

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider><MemoryRouter>{ui}</MemoryRouter></ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  hasPermission.mockReset();
  hasPermission.mockReturnValue(true);
  useReconcileExpected.mockReset();
});
afterEach(() => setLanguage("en"));

describe("AnswerCell", () => {
  it("shows the one answer and the ACH pull it belongs to", () => {
    wrap(<AnswerCell row={row({ answer: "ach", ach_pull: PULL } as Partial<BankTransactionRow>)} />);
    expect(screen.getByText("ACH pull")).toBeInTheDocument();
    expect(screen.getByText(/Intermex pull/)).toBeInTheDocument();
  });

  it("says why a person is needed when the amount is off", () => {
    wrap(<AnswerCell row={row({
      answer: "to_review", review_reason: "ach_amount_off", ach_pull: PULL,
    } as Partial<BankTransactionRow>)} />);
    expect(screen.getByText("To review")).toBeInTheDocument();
    expect(screen.getByText(
      "The bank took $1,250.00; the daily book says $1,200.00 for Intermex.",
    )).toBeInTheDocument();
  });

  it("shows nothing for a row with no answer yet", () => {
    const { container } = wrap(<AnswerCell row={row({})} />);
    expect(container.textContent).toBe("");
  });

  it("puts the answer and reason in the CSV", () => {
    expect(answerCsv(row({ answer: "to_review", review_reason: "no_rule" } as Partial<BankTransactionRow>)))
      .toBe("To review: No rule or match recognised it.");
    expect(answerCsv(row({ answer: "on_books" } as Partial<BankTransactionRow>))).toBe("On the daily book");
    expect(answerCsv(row({}))).toBe("");
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    wrap(<AnswerCell row={row({ answer: "to_review", review_reason: "no_rule" } as Partial<BankTransactionRow>)} />);
    expect(englishLeftovers(document.body, ["reconcile."])).toEqual([]);
  });
});

describe("Transfers between your accounts", () => {
  it("shows a paired transfer and the account on the other side", () => {
    wrap(<AnswerCell row={row({
      answer: "transfer", transfer_account: "••0230",
    } as Partial<BankTransactionRow>)} />);
    expect(screen.getByText("Transfer between your accounts")).toBeInTheDocument();
    expect(screen.getByText("Other side: ••0230")).toBeInTheDocument();
    expect(answerCsv(row({ answer: "transfer" } as Partial<BankTransactionRow>)))
      .toBe("Transfer between your accounts");
  });

  it("asks what an unpaired transfer was for, with the category picker", () => {
    wrap(<NextStep
      row={row({ answer: "to_review", review_reason: "transfer_alone" } as Partial<BankTransactionRow>)}
      groups={[]} labels={new Map()} bookable={new Set()} smallCents={500}
      onChanged={() => {}} onMakeRule={() => {}}
    />);
    expect(screen.getByText(
      "Nothing came into your other account. If the money left the business, pick what it was for.",
    )).toBeInTheDocument();
    expect(screen.getByText("category picker")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Find it in the daily book" })).toBeNull();
  });

  it("a row whose invoice was changed says so, with the picker", () => {
    wrap(<NextStep
      row={row({ answer: "to_review", review_reason: "invoice_changed" } as Partial<BankTransactionRow>)}
      groups={[]} labels={new Map()} bookable={new Set()} smallCents={500}
      onChanged={() => {}} onMakeRule={() => {}}
    />);
    expect(screen.getByText(
      "It paid a vendor's invoice, and the two no longer match. What was it for?",
    )).toBeInTheDocument();
    expect(screen.getByText("category picker")).toBeInTheDocument();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    wrap(<AnswerCell row={row({
      answer: "transfer", transfer_account: "••0230",
    } as Partial<BankTransactionRow>)} />);
    wrap(<AnswerCell row={row({
      answer: "to_review", review_reason: "transfer_alone",
    } as Partial<BankTransactionRow>)} />);
    expect(englishLeftovers(document.body, ["reconcile."])).toEqual([]);
  });
});

// The company was late around a holiday (owner, 2026-12-30).
describe("An ACH pull that took other days", () => {
  const DAYS = ["2026-12-09", "2026-12-10", "2026-12-11"];
  const off = (suggested: string[]) => wrap(<NextStep
    row={row({
      answer: "to_review", review_reason: "ach_amount_off",
      ach_pull: { ...PULL, days: DAYS.slice(1), suggested_days: suggested },
    } as Partial<BankTransactionRow>)}
    groups={[]} labels={new Map()} bookable={new Set()} smallCents={500}
    onChanged={() => {}} onMakeRule={() => {}}
  />);

  it("offers the days that add up, in place of a missing send", async () => {
    changeAchDays.mockResolvedValue({ pull: { scheduled_on: "2026-12-14" }, learned_word: "" });
    off(DAYS);
    expect(screen.queryByText(/missing a send/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "It covers Dec 9 to Dec 11" }));
    expect(changeAchDays).toHaveBeenCalledWith({
      schedule_id: 3, scheduled_on: "2026-12-14", days: DAYS });
    expect(await screen.findByText("Days saved")).toBeInTheDocument();
  });

  it("says so when the server refuses", async () => {
    changeAchDays.mockRejectedValue(new Error("no"));
    off(DAYS);
    await userEvent.click(screen.getByRole("button", { name: /It covers/ }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("opens the pull on its days when none add up", async () => {
    off([]);
    expect(screen.queryByRole("button", { name: /It covers/ })).not.toBeInTheDocument();
    expect(screen.getByText(/missing a send/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Change days" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("pull 3 2026-12-14 days");
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    off(DAYS);
    expect(screen.getByRole("button", { name: /^Cubre / })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["reconcile.ach", "ach.changeDays"])).toEqual([]);
  });
});

describe("RowPanel", () => {
  it("opens the ACH pull popup for someone who may read batches", async () => {
    wrap(<RowPanel row={row({ answer: "ach", ach_pull: PULL } as Partial<BankTransactionRow>)} matching />);
    expect(screen.getByText("books cell")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open the pull" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("pull 3 2026-12-14");
  });

  it("hides the pull button without batches read", () => {
    hasPermission.mockReturnValue(false);
    wrap(<RowPanel row={row({ answer: "ach", ach_pull: PULL } as Partial<BankTransactionRow>)} matching />);
    expect(screen.queryByRole("button", { name: "Open the pull" })).not.toBeInTheDocument();
  });

  it("leaves out the daily book part when matching is off", () => {
    wrap(<RowPanel row={row({ answer: "tag" } as Partial<BankTransactionRow>)} matching={false} />);
    expect(screen.queryByText("books cell")).not.toBeInTheDocument();
    expect(screen.getByText("Not counted")).toBeInTheDocument();
  });
});

describe("ExpectedTable", () => {
  const ROWS = [
    { kind: "ach_pull", day: "2026-12-14", amount: 1200, status: "not_seen",
      label: "Intermex", entry_id: null, entry_kind: null, pull: { ...PULL, status: "not_seen" } as unknown as AchPullRow },
    { kind: "entry", day: "2026-12-13", amount: 300, status: "waiting",
      label: "Cash drop", entry_id: 9, entry_kind: "drop", pull: null },
  ];

  it("lists ACH pulls and daily book entries waiting for the bank", () => {
    useReconcileExpected.mockReturnValue({
      data: { enabled: true, rows: ROWS }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    wrap(<ExpectedTable />);
    expect(screen.getByText("Intermex ACH pull")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cash drop" }))
      .toHaveAttribute("href", "/daily/edit?date=2026-12-13");
    expect(screen.getByText("$1,200.00")).toBeInTheDocument();
  });

  it("opens the pull popup from an ACH row", async () => {
    useReconcileExpected.mockReturnValue({
      data: { enabled: true, rows: ROWS }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    wrap(<ExpectedTable />);
    await userEvent.click(screen.getByText("Intermex ACH pull"));
    expect(await screen.findByRole("dialog")).toHaveTextContent("pull of Intermex");
  });

  const check = (day: string, ids: number[], number: string, vendor = "Frio Distributing") => ({
    kind: "vendor_check", day, amount: 500, status: "waiting", label: vendor,
    entry_id: null, entry_kind: null, pull: null,
    vendor_payment: {
      vendor_id: 3, vendor_name: vendor, total: 500, same_check: false,
      invoices: ids.map((id) => ({
        id, invoice_number: String(id), invoice_date: day, total: 500 / ids.length,
        status: "paid", paid_how: "check", check_number: number,
      })),
    },
  });

  it("a check written to a vendor waits here, with the way to its invoice", () => {
    useReconcileExpected.mockReturnValue({
      data: {
        enabled: true,
        rows: [...ROWS, check("2026-12-12", [17], "1042"), check("2026-12-11", [18, 19], "#01043"),
          check("2026-12-10", [20], "")],
      },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    wrap(<ExpectedTable />);
    const link = (name: string) => screen.getByRole("link", { name });
    expect(link("Check 1042 to Frio Distributing")).toHaveAttribute("href", "/purchase-invoices/17");
    // One check, two invoices: the list, searched by the check, which
    // the other may have without its first zero.
    expect(link("Check #01043 to Frio Distributing")).toHaveAttribute("href", "/purchase-invoices?q=1043");
    expect(link("Check to Frio Distributing")).toHaveAttribute("href", "/purchase-invoices/20");
    // Only the pull opens something: its row is the one to click.
    expect(screen.getAllByRole("button", { name: /^Open/ })).toHaveLength(1);
  });

  it("finds a waiting check by its number or its vendor, and sorts by who", async () => {
    useReconcileExpected.mockReturnValue({
      data: {
        enabled: true,
        rows: [...ROWS, check("2026-12-12", [17], "1042"), check("2026-12-11", [18], "207", "Acme Dairy"),
          check("2026-12-10", [20], "1043"), check("2026-12-09", [21], "208", "Acme Dairy")],
      },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    wrap(<ExpectedTable />);
    // The row of a pull is a button, so the rows are read as the table has them.
    const whats = () => [...document.querySelectorAll("tbody tr")]
      .map((r) => r.children[1].textContent);
    const box = screen.getByRole("searchbox");
    await userEvent.type(box, "1042");
    expect(whats()).toEqual(["Check 1042 to Frio Distributing"]);
    await userEvent.clear(box);
    await userEvent.type(box, "acme");
    expect(whats()).toEqual(["Check 207 to Acme Dairy", "Check 208 to Acme Dairy"]);
    await userEvent.clear(box);
    await userEvent.click(screen.getByRole("button", { name: /^What/ }));
    expect(whats()).toEqual([
      "Check 207 to Acme Dairy", "Check 208 to Acme Dairy", "Cash drop",
      "Check 1042 to Frio Distributing", "Check 1043 to Frio Distributing", "Intermex ACH pull",
    ]);
  });

  it("says so when nothing is waiting", () => {
    useReconcileExpected.mockReturnValue({
      data: { enabled: true, rows: [] }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    wrap(<ExpectedTable />);
    expect(screen.getByText("Nothing is waiting for the bank")).toBeInTheDocument();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    useReconcileExpected.mockReturnValue({
      data: { enabled: true, rows: ROWS }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    wrap(<ExpectedTable />);
    expect(englishLeftovers(document.body, ["reconcile."])).toEqual([]);
  });
});
