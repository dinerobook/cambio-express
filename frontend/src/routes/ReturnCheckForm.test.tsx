import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ReturnCheckForm from "./ReturnCheckForm";
import { ReturnCheckFormModal } from "../components/ReturnCheckFormModal";
import { RETURN_CHECK_STATUS_TONES, type ReturnCheckRow } from "../api/returnChecks";
import { Pill, ToastProvider, type PillTone } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { todayIso } from "../lib/datetime";
import { TEST_ADMIN } from "../test/setup";

// Returned checks. Add is a popup (ReturnCheckFormModal, owner
// 2026-12-04): the body that reaches the API (amounts as numbers, date
// as YYYY-MM-DD), the batch preset. The check's own page (edit):
// recovery payments (record / remove) and the write-off transitions
// (loss / fraud / reopen), every one of which asks first. Status uses
// the shared tone map and Remove needs return_checks.delete. Both use
// the same fields (ReturnCheckFields).

const createReturnCheck = vi.fn();
const updateReturnCheck = vi.fn();
const markLoss = vi.fn();
const markFraud = vi.fn();
const reopenReturnCheck = vi.fn();
const createReturnCheckPayment = vi.fn();
const deleteReturnCheckPayment = vi.fn();
const deleteReturnCheck = vi.fn();
const useReturnCheck = vi.fn();
const useReturnCheckPayments = vi.fn();
const useReturnCheckBatches = vi.fn();
const useReturnCheckBatch = vi.fn();
const refetch = vi.fn();

vi.mock("../api/returnChecks", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/returnChecks")>();
  return {
    ...real,
    createReturnCheck: (...a: unknown[]) => createReturnCheck(...a),
    updateReturnCheck: (...a: unknown[]) => updateReturnCheck(...a),
    markLoss: (...a: unknown[]) => markLoss(...a),
    markFraud: (...a: unknown[]) => markFraud(...a),
    reopenReturnCheck: (...a: unknown[]) => reopenReturnCheck(...a),
    createReturnCheckPayment: (...a: unknown[]) => createReturnCheckPayment(...a),
    deleteReturnCheckPayment: (...a: unknown[]) => deleteReturnCheckPayment(...a),
    deleteReturnCheck: (...a: unknown[]) => deleteReturnCheck(...a),
    useReturnCheck: (id: number | undefined) => useReturnCheck(id),
    useReturnCheckPayments: (id: number | undefined) => useReturnCheckPayments(id),
    useReturnCheckBatches: (q: unknown) => useReturnCheckBatches(q),
    useReturnCheckBatch: (id: number | undefined) => useReturnCheckBatch(id),
    // The name suggestions ask the tracking list; none here.
    useReturnCheckParties: () => ({ data: undefined }),
  };
});

function check(over: Partial<ReturnCheckRow> = {}): ReturnCheckRow {
  return {
    id: 5, bounced_on: "2026-10-02", customer_name: "Ana Ruiz",
    company_name: "Ruiz Foods", check_number: "1042", payer_bank: "Chase",
    amount: 500, return_check_fee: 25, status: "pending",
    status_changed_on: "", notes: "", recovered_total: 100, payment_count: 1,
    batch_id: null, batch_reference: "", routing_number: "", account_number: "",
    in_bank: false,
    ...over,
  };
}

const payment = {
  id: 11, return_check_id: 5, amount: 100, paid_on: "2026-10-03",
  method: "cash", notes: "at counter",
};

function setEdit(over: Partial<ReturnCheckRow> = {}) {
  useReturnCheck.mockReturnValue({
    data: { return_check: check(over) }, isLoading: false, refetch,
  });
  useReturnCheckPayments.mockReturnValue({
    data: { payments: [payment] }, isLoading: false,
  });
}

const BATCH = {
  id: 7, returned_on: "2026-11-10", reference: "RTN-77", notes: "",
  check_count: 2, amount_total: 550, fee_total: 25, recovered_total: 0,
  open_count: 2, companies: ["Acme LLC"],
};

let qc: QueryClient;
// The returned-checks list as the list page cached it.
const LIST_KEY = ["return-checks", "list", 1, "all"];
const listInvalidated = () => qc.getQueryState(LIST_KEY)?.isInvalidated;

function renderForm(path: string) {
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/return-checks/:id/edit" element={<ReturnCheckForm />} />
            <Route path="/return-checks" element={<div>checks list</div>} />
            <Route path="/return-checks/batches/:id" element={<div>batch page</div>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

const onClose = vi.fn();

function renderAdd(batchId: number | null = null) {
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <ReturnCheckFormModal batchId={batchId} onClose={onClose} />
      </ToastProvider>
    </QueryClientProvider>,
  );
}

function pillStyle(tone: PillTone) {
  const { unmount, container } = render(<Pill tone={tone} dot>x</Pill>);
  const css = container.firstElementChild!.getAttribute("style");
  unmount();
  return css;
}

beforeEach(() => {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  qc.setQueryData(LIST_KEY, { items: [] });
  for (const f of [
    createReturnCheck, updateReturnCheck, markLoss, markFraud,
    reopenReturnCheck, createReturnCheckPayment, deleteReturnCheckPayment,
    deleteReturnCheck,
    useReturnCheck, useReturnCheckPayments, useReturnCheckBatches,
    useReturnCheckBatch, refetch, onClose,
  ]) {
    f.mockReset();
  }
  useReturnCheckBatches.mockReturnValue({ data: { rows: [BATCH], total: 1, page: 1, total_pages: 1 } });
  useReturnCheckBatch.mockImplementation((id: number | undefined) => ({
    data: id === BATCH.id ? { batch: BATCH, checks: [] } : undefined,
  }));
  useReturnCheck.mockReturnValue({ data: undefined, isLoading: false, refetch });
  useReturnCheckPayments.mockReturnValue({ data: undefined, isLoading: false });
  refetch.mockResolvedValue({});
});

describe("Add returned check popup", () => {
  it("keeps Create disabled until customer and company are filled", async () => {
    renderAdd();
    expect(screen.getByRole("dialog", { name: "New returned check" })).toBeInTheDocument();
    const submit = screen.getByRole("button", { name: "Create return check" });
    expect(submit).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Customer name"), "Ana");
    expect(submit).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Company name"), "Ruiz Foods");
    expect(submit).toBeEnabled();
  });

  it("sends numeric amounts and the bounce date, then closes", async () => {
    createReturnCheck.mockResolvedValue({});
    renderAdd();
    await userEvent.type(screen.getByLabelText("Customer name"), "Ana Ruiz");
    await userEvent.type(screen.getByLabelText("Company name"), "Ruiz Foods");
    await userEvent.type(screen.getByLabelText("Check number"), "1042");
    await userEvent.type(screen.getByLabelText(/^Amount/), "500.25");
    await userEvent.type(screen.getByLabelText(/^Return check fee/), "25");
    await userEvent.click(screen.getByRole("button", { name: "Create return check" }));

    await waitFor(() => expect(createReturnCheck).toHaveBeenCalledTimes(1));
    expect(createReturnCheck).toHaveBeenCalledWith({
      bounced_on: todayIso(),
      customer_name: "Ana Ruiz",
      company_name: "Ruiz Foods",
      check_number: "1042",
      payer_bank: "",
      amount: 500.25,
      return_check_fee: 25,
      notes: "",
      batch_id: null,
      routing_number: "",
      account_number: "",
    });
    expect(await screen.findByText("Return check recorded.")).toBeInTheDocument();
    expect(onClose).toHaveBeenCalled();
    // The list behind the popup refetches instead of showing old rows.
    expect(listInvalidated()).toBe(true);
  });

  it("shows the server error and stays open when create fails", async () => {
    createReturnCheck.mockRejectedValue(
      new ApiError(422, "Amount must be positive.", { detail: { field: "amount" } }),
    );
    renderAdd();
    await userEvent.type(screen.getByLabelText("Customer name"), "Ana");
    await userEvent.type(screen.getByLabelText("Company name"), "Ruiz Foods");
    await userEvent.click(screen.getByRole("button", { name: "Create return check" }));
    expect(await screen.findByText("Amount must be positive.")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
    expect(listInvalidated()).toBe(false);
  });

  it("Cancel closes without a call (closing a popup is explicit)", async () => {
    renderAdd();
    await userEvent.type(screen.getByLabelText("Customer name"), "Ana");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalled();
    expect(createReturnCheck).not.toHaveBeenCalled();
  });

  it("has no status bar, payments or Delete", () => {
    renderAdd();
    expect(screen.queryByText("Recovery payments")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark loss" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete check" })).not.toBeInTheDocument();
  });
});

describe("Add returned check: batch and routing", () => {
  it("opened from a batch: no date field, saves into the batch on its day", async () => {
    createReturnCheck.mockResolvedValue({});
    renderAdd(7);
    expect(screen.getByLabelText(/^Batch \(optional\)/)).toHaveValue("7");
    expect(screen.queryByLabelText("Bounced on")).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Customer name"), "Ana Ruiz");
    await userEvent.type(screen.getByLabelText("Company name"), "Acme LLC");
    await userEvent.type(screen.getByLabelText("Routing # (optional)"), "021-000-021");
    await userEvent.type(screen.getByLabelText(/^Amount/), "100");
    await userEvent.click(screen.getByRole("button", { name: "Create return check" }));
    await waitFor(() => expect(createReturnCheck).toHaveBeenCalledTimes(1));
    expect(createReturnCheck).toHaveBeenCalledWith(expect.objectContaining({
      batch_id: 7, bounced_on: "2026-11-10", routing_number: "021000021",
    }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("picking no batch brings the date back; picking one hides it", async () => {
    renderAdd();
    const picker = screen.getByLabelText(/^Batch \(optional\)/);
    expect(picker).toHaveValue("");
    expect(screen.getByLabelText("Bounced on")).toBeInTheDocument();
    expect(within(picker).getByRole("option", { name: "Nov 10, 2026 · RTN-77" })).toBeInTheDocument();
    await userEvent.selectOptions(picker, "7");
    expect(screen.queryByLabelText("Bounced on")).not.toBeInTheDocument();
    await userEvent.selectOptions(picker, "");
    expect(screen.getByLabelText("Bounced on")).toBeInTheDocument();
  });
});

describe("ReturnCheckForm batch and routing", () => {
  it("edit shows the check's batch and routing / account and can take it out of the batch", async () => {
    setEdit({ batch_id: 7, batch_reference: "RTN-77", routing_number: "021000021", account_number: "555" });
    updateReturnCheck.mockResolvedValue({});
    renderForm("/return-checks/5/edit");
    expect(screen.getByLabelText(/^Batch \(optional\)/)).toHaveValue("7");
    expect(screen.getByLabelText("Routing # (optional)")).toHaveValue("021000021");
    expect(screen.getByLabelText("Account # (optional)")).toHaveValue("555");
    await userEvent.selectOptions(screen.getByLabelText(/^Batch \(optional\)/), "");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateReturnCheck).toHaveBeenCalledTimes(1));
    expect(updateReturnCheck).toHaveBeenCalledWith(5, expect.objectContaining({
      batch_id: null, bounced_on: "2026-10-02", routing_number: "021000021",
    }));
  });
});

describe("ReturnCheckForm edit", () => {
  it("hydrates the form and PUTs the changed values", async () => {
    setEdit();
    updateReturnCheck.mockResolvedValue({});
    renderForm("/return-checks/5/edit");
    expect(screen.getByLabelText("Customer name")).toHaveValue("Ana Ruiz");
    await userEvent.clear(screen.getByLabelText("Payer bank"));
    await userEvent.type(screen.getByLabelText("Payer bank"), "Wells Fargo");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(updateReturnCheck).toHaveBeenCalledTimes(1));
    expect(updateReturnCheck).toHaveBeenCalledWith(5, {
      bounced_on: "2026-10-02",
      customer_name: "Ana Ruiz",
      company_name: "Ruiz Foods",
      check_number: "1042",
      payer_bank: "Wells Fargo",
      amount: 500,
      return_check_fee: 25,
      notes: "",
      batch_id: null,
      routing_number: "",
      account_number: "",
    });
    expect(await screen.findByText("Return check updated.")).toBeInTheDocument();
    expect(listInvalidated()).toBe(true);
  });

  it("shows recovered-of-total (face amount plus fee) with the status tone", () => {
    setEdit();
    renderForm("/return-checks/5/edit");
    const bar = screen.getByText(/Recovered/).parentElement!;
    expect(bar).toHaveTextContent("Recovered $100.00 of $525.00");
    const pill = screen.getByText("Pending");
    expect(pill.getAttribute("style"))
      .toBe(pillStyle(RETURN_CHECK_STATUS_TONES.pending));
  });

  it.each([["loss"], ["fraud"]])(
    "paints %s with the negative tone and offers Reopen instead of write-offs",
    (status) => {
      setEdit({ status });
      renderForm("/return-checks/5/edit");
      const label = status.charAt(0).toUpperCase() + status.slice(1);
      expect(screen.getByText(label).getAttribute("style"))
        .toBe(pillStyle(RETURN_CHECK_STATUS_TONES[status]));
      expect(screen.getByRole("button", { name: "Reopen" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Mark loss" })).not.toBeInTheDocument();
      // A closed check takes no payments and its payments cannot be removed.
      expect(screen.queryByRole("button", { name: "Record payment" })).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
    },
  );

  it("has no Reopen on a recovered check", () => {
    setEdit({ status: "recovered", recovered_total: 525 });
    renderForm("/return-checks/5/edit");
    expect(screen.queryByRole("button", { name: "Reopen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark loss" })).not.toBeInTheDocument();
  });
});

describe("ReturnCheckForm failed load", () => {
  it("shows an error with Retry instead of spinning forever", async () => {
    useReturnCheck.mockReturnValue({
      data: undefined, isLoading: false, isFetching: false, isError: true,
      refetch,
    });
    renderForm("/return-checks/5/edit");
    expect(screen.getByRole("alert"))
      .toHaveTextContent("Could not load this returned check.");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });
});

describe("ReturnCheckForm status transitions", () => {
  it.each([
    ["Mark loss", () => markLoss],
    ["Mark fraud", () => markFraud],
  ])("%s asks first, then calls the API and refreshes the check and the list", async (label, fn) => {
    setEdit();
    fn().mockResolvedValue({});
    renderForm("/return-checks/5/edit");
    await userEvent.click(screen.getByRole("button", { name: label }));
    expect(fn()).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(`${label} this return check?`)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: label }));
    // The day the loss counts on the P&L: today unless changed.
    await waitFor(() => expect(fn()).toHaveBeenCalledWith(5, todayIso()));
    await waitFor(() => expect(listInvalidated()).toBe(true));
  });

  it("every change is read again by the Monthly P&L, the bank and the dashboard", async () => {
    const keys = [["monthly", "report", 1, 2026, 10], ["bank", "x"], ["dashboard", "x"]];
    keys.forEach((k) => qc.setQueryData(k, {}));
    setEdit();
    markLoss.mockResolvedValue({});
    renderForm("/return-checks/5/edit");
    await userEvent.click(screen.getByRole("button", { name: "Mark loss" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("Counts on")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Mark loss" }));
    await waitFor(() => keys.forEach(
      (k) => expect(qc.getQueryState(k)?.isInvalidated, k[0] as string).toBe(true),
    ));
  });

  it("cancelling the confirm does nothing", async () => {
    setEdit();
    renderForm("/return-checks/5/edit");
    await userEvent.click(screen.getByRole("button", { name: "Mark loss" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(markLoss).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("Reopen confirms with a non-destructive prompt, then calls the API", async () => {
    setEdit({ status: "loss" });
    reopenReturnCheck.mockResolvedValue({});
    renderForm("/return-checks/5/edit");
    await userEvent.click(screen.getByRole("button", { name: "Reopen" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/Re-opens this check for collection/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Reopen" }));
    await waitFor(() => expect(reopenReturnCheck).toHaveBeenCalledWith(5));
  });

  it("surfaces a server refusal instead of closing silently", async () => {
    setEdit();
    markFraud.mockRejectedValue(new ApiError(409, "Check already has payments.", null));
    renderForm("/return-checks/5/edit");
    await userEvent.click(screen.getByRole("button", { name: "Mark fraud" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Mark fraud" }));
    // The open dialog hides the page behind it from the a11y tree.
    expect(await screen.findByText("Check already has payments.", {}, { timeout: 2000 }))
      .toBeInTheDocument();
    expect(listInvalidated()).toBe(false);
  });
});

describe("ReturnCheckForm recovery payments", () => {
  it("says which payments change the daily book's cash", async () => {
    setEdit();
    renderForm("/return-checks/5/edit");
    expect(screen.getByText("Adds to that day's cash in the daily book.")).toBeInTheDocument();
    const method = screen.getByLabelText(/^Method/);
    for (const m of ["zelle", "wire", "cashiers_check", "check"]) {
      await userEvent.selectOptions(method, m);
      expect(screen.getByText("Goes to the bank. The daily book's cash does not change."))
        .toBeInTheDocument();
    }
  });

  it("lists payments and records one with a numeric amount", async () => {
    setEdit();
    createReturnCheckPayment.mockResolvedValue({});
    renderForm("/return-checks/5/edit");
    const row = screen.getByText("at counter").closest("tr")!;
    expect(row).toHaveTextContent("$100.00");
    expect(row).toHaveTextContent("Oct 3, 2026");

    // $525 owed - $100 recovered.
    expect(screen.getByText("Up to $425.00 remaining.")).toBeInTheDocument();
    const record = screen.getByRole("button", { name: "Record payment" });
    expect(record).toBeDisabled();
    const form = record.closest("form")!;
    await userEvent.type(within(form).getByLabelText(/^Amount/), "150.75");
    await userEvent.selectOptions(within(form).getByLabelText(/^Method/), "zelle");
    await userEvent.type(within(form).getByLabelText("Note (optional)"), "from Ana");
    await userEvent.click(record);

    await waitFor(() => expect(createReturnCheckPayment).toHaveBeenCalledTimes(1));
    expect(createReturnCheckPayment).toHaveBeenCalledWith(5, {
      paid_on: todayIso(), amount: 150.75, method: "zelle", note: "from Ana",
    });
  });

  it("shows the server's message when recording fails", async () => {
    setEdit();
    createReturnCheckPayment.mockRejectedValue(
      new ApiError(400, "Payment exceeds the remaining balance.", null),
    );
    renderForm("/return-checks/5/edit");
    const form = screen.getByRole("button", { name: "Record payment" }).closest("form")!;
    await userEvent.type(within(form).getByLabelText(/^Amount/), "9999");
    await userEvent.click(screen.getByRole("button", { name: "Record payment" }));
    expect(await screen.findByText("Payment exceeds the remaining balance."))
      .toBeInTheDocument();
  });

  it("asks before removing a payment, then deletes that payment", async () => {
    setEdit();
    deleteReturnCheckPayment.mockResolvedValue({});
    renderForm("/return-checks/5/edit");
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(deleteReturnCheckPayment).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Remove the $100.00 payment from Oct 3, 2026?");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(deleteReturnCheckPayment).toHaveBeenCalledWith(5, 11));
  });

  it("shows the server's message when removal fails", async () => {
    setEdit();
    deleteReturnCheckPayment.mockRejectedValue(new ApiError(409, "Day is locked.", null));
    renderForm("/return-checks/5/edit");
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Remove" }));
    expect(await screen.findByText("Day is locked.", {}, { timeout: 2000 }))
      .toBeInTheDocument();
  });

  it("hides Remove without return_checks.delete (the API refuses it)", () => {
    setCurrentIdentity({
      ...TEST_ADMIN,
      permissions: TEST_ADMIN.permissions.filter((p) => p !== "return_checks.delete"),
    });
    setEdit();
    renderForm("/return-checks/5/edit");
    expect(screen.getByText("at counter")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
  });
});


describe("ReturnCheckForm delete (a check entered by mistake)", () => {
  function setNoPayments(over: Partial<ReturnCheckRow> = {}) {
    setEdit({ recovered_total: 0, payment_count: 0, ...over });
    useReturnCheckPayments.mockReturnValue({ data: { payments: [] }, isLoading: false });
  }

  it("asks first, then deletes and goes back to the list", async () => {
    setNoPayments();
    deleteReturnCheck.mockResolvedValue({ ok: true });
    renderForm("/return-checks/5/edit");
    await userEvent.click(screen.getByRole("button", { name: "Delete check" }));
    expect(deleteReturnCheck).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Delete this returned check?");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete check" }));
    await waitFor(() => expect(deleteReturnCheck).toHaveBeenCalledWith(5));
    expect(await screen.findByText("checks list")).toBeInTheDocument();
    expect(listInvalidated()).toBe(true);
  });

  it("a batched check goes back to its batch", async () => {
    setNoPayments({ batch_id: 7 });
    deleteReturnCheck.mockResolvedValue({ ok: true });
    renderForm("/return-checks/5/edit");
    await userEvent.click(screen.getByRole("button", { name: "Delete check" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete check" }));
    expect(await screen.findByText("batch page")).toBeInTheDocument();
  });

  it("cancelling the confirm deletes nothing", async () => {
    setNoPayments();
    renderForm("/return-checks/5/edit");
    await userEvent.click(screen.getByRole("button", { name: "Delete check" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(deleteReturnCheck).not.toHaveBeenCalled();
    expect(screen.queryByText("checks list")).not.toBeInTheDocument();
  });

  it("shows the server's refusal in the dialog and stays", async () => {
    setNoPayments();
    deleteReturnCheck.mockRejectedValue(
      new ApiError(409, "Remove this check's paybacks before deleting it.", null),
    );
    renderForm("/return-checks/5/edit");
    await userEvent.click(screen.getByRole("button", { name: "Delete check" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete check" }));
    expect(await screen.findByText("Remove this check's paybacks before deleting it."))
      .toBeInTheDocument();
    expect(screen.queryByText("checks list")).not.toBeInTheDocument();
  });

  it("is not offered while the check has payments; says to remove them first", () => {
    setEdit();
    renderForm("/return-checks/5/edit");
    expect(screen.queryByRole("button", { name: "Delete check" })).not.toBeInTheDocument();
    expect(screen.getByText("To delete this check, remove its payments first.")).toBeInTheDocument();
  });

  it("is hidden, hint too, without return_checks.delete (employees by default)", () => {
    setCurrentIdentity({
      ...TEST_ADMIN,
      permissions: TEST_ADMIN.permissions.filter((p) => p !== "return_checks.delete"),
    });
    setNoPayments();
    const { unmount } = renderForm("/return-checks/5/edit");
    expect(screen.queryByRole("button", { name: "Delete check" })).not.toBeInTheDocument();
    unmount();
    setEdit();
    renderForm("/return-checks/5/edit");
    expect(screen.queryByText("To delete this check, remove its payments first.")).not.toBeInTheDocument();
  });
});
