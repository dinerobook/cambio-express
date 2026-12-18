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
}));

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

describe("RowPanel", () => {
  it("opens the ACH pull popup for someone who may read batches", async () => {
    wrap(<RowPanel row={row({ answer: "ach", ach_pull: PULL } as Partial<BankTransactionRow>)} matching />);
    expect(screen.getByText("books cell")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open the pull" }));
    // The popup waits for the pull's detail from the server.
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

  it("says so when nothing is waiting", () => {
    useReconcileExpected.mockReturnValue({
      data: { enabled: true, rows: [] }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    wrap(<ExpectedTable />);
    expect(screen.getByText("Nothing is waiting for the bank.")).toBeInTheDocument();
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
