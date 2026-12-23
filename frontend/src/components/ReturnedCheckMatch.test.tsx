import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LinkedReturnedCheck, ReturnedCheckBank, ReturnedCheckModal } from "./ReturnedCheckMatch";
import { LastTimeForAll, NextStep, RowPanel } from "./ReconcileParts";
import { ToastProvider } from "./ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import type { BankTransactionRow } from "../api/bankSync";

// A returned check and the bank row that took it back are the same
// money (owner, 2026-12-23): Reconcile links them, or adds the check
// nobody typed; the check's page shows its bank side.

const api = {
  linkReturnChecks: vi.fn(), rejectReturnCheck: vi.fn(),
  uncategorizeTransaction: vi.fn(), acceptBankSuggestions: vi.fn(),
};
const candidates = vi.fn();
const checkBank = vi.fn();
const createReturnCheck = vi.fn();

vi.mock("../api/bankSync", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/bankSync")>()),
  linkReturnChecks: (...a: unknown[]) => api.linkReturnChecks(...a),
  rejectReturnCheck: (...a: unknown[]) => api.rejectReturnCheck(...a),
  uncategorizeTransaction: (...a: unknown[]) => api.uncategorizeTransaction(...a),
  acceptBankSuggestions: (...a: unknown[]) => api.acceptBankSuggestions(...a),
  useReturnCheckCandidates: () => candidates(),
  useCheckBank: (...a: unknown[]) => checkBank(...a),
}));
vi.mock("../api/returnChecks", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/returnChecks")>()),
  createReturnCheck: (...a: unknown[]) => createReturnCheck(...a),
  useReturnCheckDefaults: () => ({ data: undefined }),
  useReturnCheckParties: () => ({ data: undefined }),
}));
vi.mock("./BankCategoryCell", () => ({ BankCategoryCell: () => <span>category picker</span> }));

const CHECK = {
  id: 31, customer_name: "Ana Ruiz", company_name: "Ruiz Foods", check_number: "1042",
  amount: 120, bounced_on: "2026-12-10", status: "pending",
};
const LUIS = { ...CHECK, id: 32, customer_name: "Luis Paz", check_number: "", amount: 80 };

function row(over: Partial<BankTransactionRow> = {}): BankTransactionRow {
  return {
    id: 7, posted_at: "2026-12-11T10:00:00", bank_date: "2026-12-11",
    description: "RETURNED ITEM", account_id: 1, account_label: "MSB", category_slug: "",
    amount: -120, amount_cents: -12_000, booked_on: null,
    answer: "to_review", review_reason: "returned_check", ...over,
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

const without = (...drop: string[]) => setCurrentIdentity({
  ...TEST_ADMIN, permissions: TEST_ADMIN.permissions.filter((p) => !drop.includes(p)),
});
const found = (data: unknown) => ({
  data, isLoading: false, isError: false, error: null, refetch: vi.fn(),
});
const step = (r: BankTransactionRow) => (
  <NextStep
    row={r} groups={[]} labels={new Map([["pl_rent", "Rent"]])} bookable={new Set()}
    smallCents={500} onChanged={() => {}} onMakeRule={() => {}}
  />
);

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  Object.values(api).forEach((f) => f.mockReset().mockResolvedValue({}));
  createReturnCheck.mockReset();
  checkBank.mockReset();
  candidates.mockReturnValue(found({
    linked: [],
    candidates: [
      { checks: [CHECK], returned_on: "2026-12-10", amount: 120 },
      { checks: [CHECK, LUIS], returned_on: "2026-12-10", amount: 200 },
    ],
  }));
});
afterEach(() => setLanguage("en"));

describe("Reconcile's returned check question", () => {
  it("asks which check it is, and links the one picked", async () => {
    wrap(step(row()));
    expect(screen.getByText("This may be a returned check. Which one is it?")).toBeInTheDocument();
    expect(screen.queryByText("category picker")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Which check is it?" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getAllByRole("button", { name: "Yes, this one" })[0]);
    await waitFor(() => expect(api.linkReturnChecks).toHaveBeenCalledWith(7, [31]));
    expect(await screen.findByText("Linked. It counts once.")).toBeInTheDocument();
  });

  it("someone who may not see returned checks gets the plain category picker", () => {
    without("return_checks.read");
    wrap(step(row()));
    expect(screen.getByText("category picker")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Which check is it?" })).not.toBeInTheDocument();
  });

  it("someone who may only read the bank gets no button", () => {
    without("bank_sync.update");
    wrap(step(row()));
    expect(screen.queryByRole("button", { name: "Which check is it?" })).not.toBeInTheDocument();
  });

  it("links a lump sum to all its checks", async () => {
    wrap(<ReturnedCheckModal row={row({ amount: -200 })} onClose={vi.fn()} />);
    expect(screen.getByText(/2 checks together/)).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Yes, this one" })[1]);
    await waitFor(() => expect(api.linkReturnChecks).toHaveBeenCalledWith(7, [31, 32]));
  });

  it("remembers that it is not a returned check", async () => {
    const onClose = vi.fn();
    wrap(<ReturnedCheckModal row={row()} onClose={onClose} />);
    await userEvent.click(screen.getByRole("button", { name: "Not a returned check" }));
    await waitFor(() => expect(api.rejectReturnCheck).toHaveBeenCalledWith(7));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("stays open with the server's reason when it is refused", async () => {
    const onClose = vi.fn();
    api.linkReturnChecks.mockRejectedValue(new ApiError(409, "That check is linked already.", null));
    wrap(<ReturnedCheckModal row={row()} onClose={onClose} />);
    await userEvent.click(screen.getAllByRole("button", { name: "Yes, this one" })[0]);
    expect(await screen.findByText("That check is linked already.")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("adds a check nobody typed, with the bank's day and amount, and links it", async () => {
    candidates.mockReturnValue(found({ linked: [], candidates: [] }));
    createReturnCheck.mockResolvedValue({ return_check: { ...CHECK, id: 40, in_bank: false } });
    wrap(<ReturnedCheckModal row={row()} onClose={vi.fn()} />);
    expect(screen.getByText("No returned check of this amount is typed yet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add it as a new check" }));
    const form = screen.getByRole("dialog");
    await userEvent.type(within(form).getByLabelText(/^Customer/), "Ana Ruiz");
    await userEvent.type(within(form).getByLabelText(/^Company/), "Ruiz Foods");
    await userEvent.click(within(form).getByRole("button", { name: "Create return check" }));
    await waitFor(() => expect(createReturnCheck).toHaveBeenCalledWith(
      expect.objectContaining({ amount: 120, bounced_on: "2026-12-11", customer_name: "Ana Ruiz" }),
    ));
    await waitFor(() => expect(api.linkReturnChecks).toHaveBeenCalledWith(7, [40]));
  });

  it("does not offer Add without return_checks.create", () => {
    without("return_checks.create");
    wrap(<ReturnedCheckModal row={row()} onClose={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Add it as a new check" })).not.toBeInTheDocument();
  });

  it("offers a retry when the checks fail to load", async () => {
    const refetch = vi.fn();
    candidates.mockReturnValue({
      data: undefined, isLoading: false, isError: true, error: new ApiError(500, "boom", null), refetch,
    });
    wrap(<ReturnedCheckModal row={row()} onClose={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(refetch).toHaveBeenCalled();
  });
});

describe("A linked returned check", () => {
  it("shows on the done row and can be undone", async () => {
    candidates.mockReturnValue(found({ linked: [CHECK], candidates: [] }));
    wrap(<RowPanel row={row({ answer: "returned_check", review_reason: "" })} matching />);
    expect(screen.getByRole("link", { name: "Ana Ruiz" })).toHaveAttribute("href", "/return-checks/31/edit");
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(api.uncategorizeTransaction).toHaveBeenCalledWith(7));
  });

  it("offers no Undo to someone who may only read the bank", () => {
    without("bank_sync.update");
    candidates.mockReturnValue(found({ linked: [CHECK], candidates: [] }));
    wrap(<LinkedReturnedCheck row={row()} />);
    expect(screen.getByText("Ana Ruiz")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
  });
});

describe("The check page's bank card", () => {
  it("shows the bank row it is linked to", () => {
    checkBank.mockReturnValue(found({ linked: row(), candidates: [] }));
    wrap(<ReturnedCheckBank checkId={31} />);
    expect(screen.getByText("RETURNED ITEM")).toBeInTheDocument();
    expect(screen.getByText("Counted once")).toBeInTheDocument();
  });

  it("links a row it could be", async () => {
    checkBank.mockReturnValue(found({ linked: null, candidates: [row()] }));
    wrap(<ReturnedCheckBank checkId={31} />);
    await userEvent.click(screen.getByRole("button", { name: "Yes, same money" }));
    await waitFor(() => expect(api.linkReturnChecks).toHaveBeenCalledWith(7, [31]));
  });

  it("says so when no bank row is there yet, the why behind its (i)", () => {
    checkBank.mockReturnValue(found({ linked: null, candidates: [] }));
    wrap(<ReturnedCheckBank checkId={31} />);
    expect(screen.getByText(/No bank transaction yet/)).toBeInTheDocument();
  });

  it("is not asked for or shown without the bank", () => {
    without("bank_sync.read");
    checkBank.mockReturnValue(found(undefined));
    const { container } = wrap(<ReturnedCheckBank checkId={31} />);
    expect(checkBank).toHaveBeenCalledWith(31, false);
    expect(container).not.toHaveTextContent("In the bank");
  });
});

describe("Last time's answer", () => {
  const known = (id: number) => row({ id, review_reason: "no_rule", suggested_slug: "pl_rent" });

  it("is one click on the row", async () => {
    api.acceptBankSuggestions.mockResolvedValue({ accepted: 1, locked: 0, maybe_in_daily_book: 0 });
    wrap(step(known(7)));
    expect(screen.getByText("Last time: Rent")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Use it" }));
    expect(api.acceptBankSuggestions).toHaveBeenCalledWith([7]);
    expect(await screen.findByText("1 transaction categorized.")).toBeInTheDocument();
  });

  it("answers every row shown at once and says what it left", async () => {
    api.acceptBankSuggestions.mockResolvedValue({ accepted: 1, locked: 1, maybe_in_daily_book: 0 });
    wrap(<LastTimeForAll rows={[known(7), known(8), row({ id: 9 })]} />);
    await userEvent.click(screen.getByRole("button", { name: "Use last time's answer for the 2 shown" }));
    expect(api.acceptBankSuggestions).toHaveBeenCalledWith([7, 8]);
    expect(await screen.findByText(/1 transaction categorized\. 1 left to review/)).toBeInTheDocument();
  });

  it("needs bank_sync.update", () => {
    without("bank_sync.update");
    wrap(<>{step(known(7))}<LastTimeForAll rows={[known(7), known(8)]} /></>);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("says why when it fails", async () => {
    api.acceptBankSuggestions.mockRejectedValue(new ApiError(500, "Try later.", null));
    wrap(step(known(7)));
    await userEvent.click(screen.getByRole("button", { name: "Use it" }));
    expect(await screen.findByText("Try later.")).toBeInTheDocument();
  });
});

it("reads in Spanish", () => {
  setLanguage("es");
  checkBank.mockReturnValue(found({ linked: null, candidates: [row()] }));
  wrap(<>
    <ReturnedCheckBank checkId={31} />
    <ReturnedCheckModal row={row()} onClose={vi.fn()} />
    {step(row({ id: 8, review_reason: "no_rule", suggested_slug: "pl_rent" }))}
  </>);
  expect(englishLeftovers(document.body, ["retMatch.", "reconcile.", "match."])).toEqual([]);
});
