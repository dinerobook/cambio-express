import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import BatchForm from "./BatchForm";
import { renderRouteWithGuard } from "../test/renderRoute";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { visit } from "../lib/places";
import { todayIso } from "../lib/datetime";

// New / edit ACH batch form: what reaches the API (amount as a
// number, date as YYYY-MM-DD), server errors shown in place, an
// edit hydrates from the server row, and leaving a dirty form asks
// first. Create is blocked until a reference is typed. The company
// picker is the store's money transfer companies from Settings, the
// same list as the transfer form and the MSB daily book.

const createBatch = vi.fn();
const updateBatch = vi.fn();
const useBatch = vi.fn();
const choices = vi.fn();
function storeCompanies(companies: string[]) {
  choices.mockReturnValue({
    data: { companies, countries: ["Mexico"] },
    isLoading: false, isError: false, refetch: vi.fn(),
  });
}

vi.mock("../api/transfers", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/transfers")>();
  return { ...real, useTransferChoices: () => choices() };
});

vi.mock("../api/batches", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/batches")>();
  return {
    ...real,
    createBatch: (...a: unknown[]) => createBatch(...a),
    updateBatch: (...a: unknown[]) => updateBatch(...a),
    useBatch: (id: number | undefined) => useBatch(id),
  };
});

vi.mock("../components/AchAutoReconcile", () => ({
  AchPullByKey: (p: {
    scheduleId: number; scheduledOn: string; changeDays?: boolean; onClose: () => void;
  }) => (
    <div role="dialog">
      {`pull ${p.scheduleId} ${p.scheduledOn}${p.changeDays ? " days" : ""}`}
      <button type="button" onClick={p.onClose}>close pull</button>
    </div>
  ),
}));

const existing = {
  id: 7, ach_date: "2026-09-30", company: "Maxi", batch_ref: "ACH-77",
  ach_amount: 1234.5, status: "Cleared", reconciled: true,
  transfer_dates: "2026-09-25..29", notes: "from statement",
  transfers_total: 1200, variance: 34.5, transfer_count: 3,
  expected_ach: 1200, card_credit: 0, card_credit_from: "",
  card_credit_next: 0, card_credit_next_to: "",
  payout_credit: 0, payout_credit_next: 0,
};

function renderForm(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/batches/new" element={<BatchForm />} />
            <Route path="/batches/:id/edit" element={<BatchForm />} />
            <Route path="/batches" element={<ListAt />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

function ListAt() {
  const { pathname, search } = useLocation();
  return <div>batches list<output>{pathname + search}</output></div>;
}

describe("BatchForm", () => {
  beforeEach(() => {
    createBatch.mockReset();
    updateBatch.mockReset();
    useBatch.mockReset();
    useBatch.mockReturnValue({ data: undefined, isLoading: false });
    storeCompanies(["Intermex", "Maxi", "Barri"]);
  });

  it("blocks Create until a batch reference is typed", async () => {
    renderForm("/batches/new");
    const submit = screen.getByRole("button", { name: "Create batch" });
    expect(submit).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Batch reference"), "ACH-1");
    expect(submit).toBeEnabled();
  });

  it("goes back to the list as it was left, on Cancel and after a save", async () => {
    window.sessionStorage.clear();
    visit("/batches", "?status=Pending&page=2", "start");
    const first = renderForm("/batches/new");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("/batches?status=Pending&page=2")).toBeInTheDocument();
    first.unmount();

    createBatch.mockResolvedValue({ batch: existing });
    renderForm("/batches/new");
    await userEvent.type(screen.getByLabelText("Batch reference"), "ACH-1");
    await userEvent.click(screen.getByRole("button", { name: "Create batch" }));
    expect(await screen.findByText("/batches?status=Pending&page=2")).toBeInTheDocument();
    window.sessionStorage.clear();
  });

  it("creates a batch with a numeric amount and today's date", async () => {
    createBatch.mockResolvedValue({ batch: existing });
    renderForm("/batches/new");
    await userEvent.type(screen.getByLabelText("Batch reference"), "ACH-1");
    await userEvent.type(screen.getByLabelText(/^ACH amount/), "1234.50");
    await userEvent.selectOptions(screen.getByLabelText("Company"), "Barri");
    await userEvent.click(screen.getByRole("button", { name: "Create batch" }));

    await waitFor(() => expect(createBatch).toHaveBeenCalledTimes(1));
    expect(createBatch).toHaveBeenCalledWith({
      ach_date: todayIso(),
      company: "Barri",
      batch_ref: "ACH-1",
      ach_amount: 1234.5,
      transfer_dates: "",
      status: "Pending",
      reconciled: false,
      notes: "",
    });
    expect(await screen.findByText("batches list")).toBeInTheDocument();
    expect(screen.getByText("Batch created.")).toBeInTheDocument();
  });

  it("shows the server's error and stays on the form when create fails", async () => {
    createBatch.mockRejectedValue(
      new ApiError(409, "Batch reference already exists.", {
        detail: { field: "batch_ref" },
      }),
    );
    renderForm("/batches/new");
    await userEvent.type(screen.getByLabelText("Batch reference"), "DUP");
    await userEvent.click(screen.getByRole("button", { name: "Create batch" }));
    expect(await screen.findByText("Batch reference already exists."))
      .toBeInTheDocument();
    expect(screen.queryByText("batches list")).not.toBeInTheDocument();
    // The form is usable again for a retry.
    expect(screen.getByRole("button", { name: "Create batch" })).toBeEnabled();
  });

  const taken = () => new ApiError(409, "taken", {
    detail: {
      code: "pull_has_batch", message: "This pull already has a batch.",
      batch_id: 31, batch_ref: "ACH-MAXI-20261109",
      ach_date: "2026-11-09", ach_amount: 1450,
    },
  });

  it("names the batch the pull already has and adds another pull when told to", async () => {
    createBatch.mockRejectedValueOnce(taken()).mockResolvedValueOnce({ batch: existing });
    renderForm("/batches/new");
    await userEvent.type(screen.getByLabelText("Batch reference"), "MINE");
    await userEvent.click(screen.getByRole("button", { name: "Create batch" }));
    expect(await screen.findByText("This pull already has a batch.")).toBeInTheDocument();
    expect(screen.getByText(/ACH-MAXI-20261109: \$1,450\.00/)).toBeInTheDocument();
    expect(createBatch.mock.calls[0][0]).not.toHaveProperty("another_pull");
    await userEvent.click(screen.getByRole("button", { name: "Save it as another pull" }));
    await waitFor(() => expect(createBatch).toHaveBeenCalledTimes(2));
    expect(createBatch.mock.calls[1][0]).toMatchObject({ batch_ref: "MINE", another_pull: true });
    expect(await screen.findByText("batches list")).toBeInTheDocument();
  });

  it("asks the same when an edit moves a batch onto a pull that has one", async () => {
    useBatch.mockReturnValue({ data: { batch: existing }, isLoading: false });
    updateBatch.mockRejectedValueOnce(taken()).mockResolvedValueOnce({ batch: existing });
    renderForm("/batches/7/edit");
    await userEvent.type(screen.getByLabelText("Batch reference"), "b");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await userEvent.click(await screen.findByRole("button", { name: "Save it as another pull" }));
    await waitFor(() => expect(updateBatch).toHaveBeenCalledTimes(2));
    expect(updateBatch.mock.calls[1][1]).toMatchObject({ batch_ref: "ACH-77b", another_pull: true });
  });

  it("opens the batch the pull already has; a change takes the question away", async () => {
    createBatch.mockRejectedValue(taken());
    renderForm("/batches/new");
    await userEvent.type(screen.getByLabelText("Batch reference"), "MINE");
    await userEvent.click(screen.getByRole("button", { name: "Create batch" }));
    await screen.findByText("This pull already has a batch.");
    await userEvent.type(screen.getByLabelText("Batch reference"), "2");
    expect(screen.queryByText("This pull already has a batch.")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Create batch" }));
    await userEvent.click(await screen.findByRole("button", { name: "Open that batch" }));
    // What was typed is not thrown away without asking.
    expect(screen.getByText(/unsaved edits on this batch/)).toBeInTheDocument();
  });

  it("falls back to a generic message for a non-API failure", async () => {
    createBatch.mockRejectedValue(new Error("network down"));
    renderForm("/batches/new");
    await userEvent.type(screen.getByLabelText("Batch reference"), "X1");
    await userEvent.click(screen.getByRole("button", { name: "Create batch" }));
    expect(await screen.findByText("Could not save batch.")).toBeInTheDocument();
  });

  it("hydrates an edit from the server row and PUTs the changes", async () => {
    useBatch.mockReturnValue({ data: { batch: existing }, isLoading: false });
    updateBatch.mockResolvedValue({ batch: existing });
    renderForm("/batches/7/edit");

    expect(screen.getByText("Edit batch #7")).toBeInTheDocument();
    expect(screen.getByLabelText("Batch reference")).toHaveValue("ACH-77");
    expect(screen.getByLabelText("Company")).toHaveValue("Maxi");
    expect(screen.getByLabelText("Status")).toHaveValue("Cleared");
    expect(screen.getByLabelText(/^ACH amount/)).toHaveValue("1,234.50");
    expect(screen.getByRole("checkbox", { name: /Batch is reconciled/ })).toBeChecked();

    await userEvent.selectOptions(screen.getByLabelText("Status"), "Returned");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(updateBatch).toHaveBeenCalledTimes(1));
    expect(updateBatch).toHaveBeenCalledWith(7, {
      ach_date: "2026-09-30",
      company: "Maxi",
      batch_ref: "ACH-77",
      ach_amount: 1234.5,
      transfer_dates: "2026-09-25..29",
      status: "Returned",
      reconciled: true,
      notes: "from statement",
    });
    expect(createBatch).not.toHaveBeenCalled();
    expect(await screen.findByText("Batch updated.")).toBeInTheDocument();
  });

  it("shows the expected ACH with the debit card credit on an edit", () => {
    useBatch.mockReturnValue({
      data: { batch: {
        ...existing, transfers_total: 303, card_credit: 106,
        payout_credit: 40,
        card_credit_from: "ACH-76", expected_ach: 157, ach_amount: 150,
        variance: -7, transfer_count: 1,
      } },
      isLoading: false,
    });
    renderForm("/batches/7/edit");
    expect(screen.getByText("Expected ACH", { selector: "h2" })).toBeInTheDocument();
    expect(screen.getByText("$303.00")).toBeInTheDocument();
    expect(screen.getByText("1 transfer")).toBeInTheDocument();
    expect(screen.getByText("-$106.00")).toBeInTheDocument();
    expect(screen.getByText("-$40.00")).toBeInTheDocument();
    expect(screen.getAllByText("From batch ACH-76")).toHaveLength(2);
    expect(screen.getByText("$157.00")).toBeInTheDocument();
    expect(screen.getByText("-$7.00")).toBeInTheDocument();
  });

  it("says where this batch's own card sends get credited", () => {
    useBatch.mockReturnValue({
      data: { batch: { ...existing, card_credit_next: 52.5, card_credit_next_to: "ACH-78" } },
      isLoading: false,
    });
    renderForm("/batches/7/edit");
    expect(screen.getByText(/\$52\.50 paid by debit card on this batch is credited on batch ACH-78\./))
      .toBeInTheDocument();
  });

  it("calls a card credit pending while the company has no next batch", () => {
    useBatch.mockReturnValue({
      data: { batch: { ...existing, card_credit_next: 52.5 } },
      isLoading: false,
    });
    renderForm("/batches/7/edit");
    expect(screen.getByText(/credited on this company's next ACH, once it is entered/))
      .toBeInTheDocument();
    expect(screen.getAllByText("None from a previous batch")).toHaveLength(2);
  });

  it("names both card sends and payouts credited on the next batch", () => {
    useBatch.mockReturnValue({
      data: { batch: {
        ...existing, card_credit_next: 52.5, payout_credit_next: 60,
        card_credit_next_to: "ACH-78",
      } },
      isLoading: false,
    });
    renderForm("/batches/7/edit");
    expect(screen.getByText(
      "$52.50 paid by debit card and $60.00 paid out on this batch are credited on batch ACH-78.",
    )).toBeInTheDocument();
  });

  // The batch DineroBook made for a pull (owner, 2026-12-30): the
  // person changes its sales days from here when the company was late.
  const auto = {
    ...existing, auto: true, ach_state: "review", status: "Pending", reconciled: false,
    transfers_total: 0, transfer_count: 0, ach_amount: 36838.69, expected_ach: 20783.74,
    variance: 16054.95,
    pull: { schedule_id: 4, scheduled_on: "2026-12-29", days: ["2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28"] },
  };

  it("shows a pull's batch its sales days and opens them to change", async () => {
    useBatch.mockReturnValue({ data: { batch: auto }, isLoading: false });
    renderForm("/batches/7/edit");
    expect(screen.getByText("Dec 25 to Dec 28")).toBeInTheDocument();
    expect(screen.getByText("$20,783.74")).toBeInTheDocument();
    expect(screen.getByText("$16,054.95")).toBeInTheDocument();
    // Nothing is linked and nothing credited: no $0 boxes.
    expect(screen.queryByText("Linked sends")).not.toBeInTheDocument();
    expect(screen.queryByText("Payout credit")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Change days" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("pull 4 2026-12-29 days");
    expect(updateBatch).not.toHaveBeenCalled();
  });

  it("only opens a reconciled pull, and keeps the boxes when sends are linked", async () => {
    useBatch.mockReturnValue({
      data: { batch: { ...auto, ach_state: "reconciled", transfer_count: 2 } }, isLoading: false,
    });
    renderForm("/batches/7/edit");
    expect(screen.getByText("Linked sends")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open the pull" }));
    expect(screen.getByRole("dialog")).toHaveTextContent(/^pull 4 2026-12-29close pull$/);
  });

  it("says the batch is gone when its pull was let go", async () => {
    useBatch.mockReturnValue({ data: { batch: auto }, isLoading: false });
    renderForm("/batches/7/edit");
    await userEvent.click(screen.getByRole("button", { name: "Change days" }));
    useBatch.mockReturnValue({
      data: { batch: auto }, isLoading: false, isError: true,
      error: new ApiError(404, "Batch not found", { detail: "Batch not found" }), refetch: vi.fn(),
    });
    await userEvent.click(screen.getByRole("button", { name: "close pull" }));
    expect(await screen.findByText("Batch not found")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  });

  it("a typed batch has no pull to open", () => {
    useBatch.mockReturnValue({ data: { batch: { ...existing, pull: null } }, isLoading: false });
    renderForm("/batches/7/edit");
    expect(screen.queryByRole("button", { name: "Change days" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open the pull" })).not.toBeInTheDocument();
  });

  it("shows no expected ACH on a new batch", () => {
    renderForm("/batches/new");
    expect(screen.queryByText("Expected ACH", { selector: "h2" })).not.toBeInTheDocument();
  });

  it("leaves straight away on Cancel when nothing changed", async () => {
    renderForm("/batches/new");
    // Clean form: Cancel leaves straight away.
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("batches list")).toBeInTheDocument();
  });

  it("confirms before discarding a dirty form", async () => {
    renderForm("/batches/new");
    await userEvent.type(screen.getByLabelText("Batch reference"), "HALF");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText(/unsaved edits on this batch/)).toBeInTheDocument();
    expect(screen.queryByText("batches list")).not.toBeInTheDocument();
    expect(createBatch).not.toHaveBeenCalled();
  });

  it("offers the store's companies and starts a new batch on the first", async () => {
    storeCompanies(["Sigue", "Intermex"]);
    createBatch.mockResolvedValue({ batch: existing });
    renderForm("/batches/new");
    const company = screen.getByLabelText("Company") as HTMLSelectElement;
    expect([...company.options].map((o) => o.value)).toEqual(["Sigue", "Intermex"]);
    expect(company).toHaveValue("Sigue");
    // Loading the list is not an unsaved edit.
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("batches list")).toBeInTheDocument();
  });

  it("keeps an edited batch's company even when Settings dropped it", async () => {
    storeCompanies(["Intermex"]);
    useBatch.mockReturnValue({ data: { batch: existing }, isLoading: false });
    updateBatch.mockResolvedValue({ batch: existing });
    renderForm("/batches/7/edit");
    expect(await screen.findByDisplayValue("ACH-77")).toBeInTheDocument();
    expect(screen.getByLabelText("Company")).toHaveValue("Maxi");
    await userEvent.type(screen.getByLabelText("Batch reference"), "b");
    await userEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(() => expect(updateBatch).toHaveBeenCalledTimes(1));
    expect(updateBatch.mock.calls[0][1]).toMatchObject({ company: "Maxi" });
  });

  it("says where to add a company when none is switched on", () => {
    storeCompanies([]);
    renderForm("/batches/new");
    expect(screen.getByText(/No money transfer companies are switched on/))
      .toBeInTheDocument();
  });

  it("asks before leaving an edited batch; a saved batch leaves without asking", async () => {
    useBatch.mockReturnValue({ data: { batch: existing }, isLoading: false });
    updateBatch.mockResolvedValue({ batch: existing });
    const user = userEvent.setup();
    renderRouteWithGuard(<BatchForm />, { path: "/batches/:id/edit", at: "/batches/7/edit" });
    expect(screen.queryByText("Unsaved changes")).toBeNull();
    await user.selectOptions(screen.getByLabelText("Status"), "Returned");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.click(await screen.findByRole("button", { name: "Keep editing" }));
    expect(screen.getByLabelText("Status")).toHaveValue("Returned");

    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Navigated to /batches")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Leave" })).toBeNull();
  });
});
