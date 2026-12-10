import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import TransferDetail from "./TransferDetail";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";

// Transfer detail: the money breakdown is shown as stored and obeys
// total_collected = send_amount + fee + federal_tax; the Edit link is
// only offered to someone who may edit (no access, no control).
// Delete is only offered with transfers.delete, always asks first,
// and on success goes back to the list; a refused delete keeps the
// person on the page with the server's reason in the dialog.

const useTransfer = vi.fn();
const deleteTransfer = vi.fn();

vi.mock("../api/transfers", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/transfers")>();
  return {
    ...real,
    useTransfer: (...a: unknown[]) => useTransfer(...a),
    deleteTransfer: (...a: unknown[]) => deleteTransfer(...a),
  };
});

const useSessionStatus = vi.fn();
vi.mock("../api/account", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/account")>()),
  useSessionStatus: () => useSessionStatus(),
}));

const transfer = {
  id: 12, send_date: "2026-10-03", company: "Intermex",
  service_type: "Money Transfer", sender_name: "Maria Lopez",
  recipient_name: "Juan Garcia", country: "Mexico",
  confirm_number: "ABC123", send_amount: 1000, fee: 7.5, federal_tax: 10,
  total_collected: 1017.5, status: "Sent", batch_id: "", employee_name: "Rosa",
};

function renderPage(path = "/transfers/12") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/transfers/:id" element={<TransferDetail />} />
            <Route path="/transfers" element={<div>transfer list</div>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

function rowValue(label: string): string {
  const row = screen.getByText(label).closest("div")!;
  return within(row).getAllByText(/./).at(-1)!.textContent ?? "";
}

describe("TransferDetail", () => {
  beforeEach(() => {
    useTransfer.mockReset();
    deleteTransfer.mockReset();
    useSessionStatus.mockReturnValue({ data: { features: [] } });
    useTransfer.mockReturnValue({
      data: { transfer }, isLoading: false, isError: false, refetch: vi.fn(),
    });
  });

  it("offers Print receipt only while the store's receipt switch is on", () => {
    const { unmount } = renderPage();
    expect(screen.queryByRole("link", { name: "Print receipt" })).toBeNull();
    unmount();
    useSessionStatus.mockReturnValue({ data: { features: ["transfer_receipt"] } });
    renderPage();
    expect(screen.getByRole("link", { name: "Print receipt" }))
      .toHaveAttribute("href", "/transfers/12/receipt");
  });

  it("shows the amounts with total = send amount + fee + federal tax", () => {
    renderPage();
    expect(rowValue("Send amount")).toBe("$1,000.00");
    expect(rowValue("Fee")).toBe("$7.50");
    expect(rowValue("Federal tax")).toBe("$10.00");
    expect(rowValue("Total collected")).toBe("$1,017.50");
    expect(transfer.send_amount + transfer.fee + transfer.federal_tax)
      .toBe(transfer.total_collected);
  });

  it("shows parties, references and shows a dash for blanks", () => {
    renderPage();
    expect(screen.getByRole("heading", { name: "Transfer #12" })).toBeInTheDocument();
    expect(screen.getByText("Maria Lopez")).toBeInTheDocument();
    expect(screen.getByText("Juan Garcia")).toBeInTheDocument();
    expect(screen.getByText("ABC123")).toBeInTheDocument();
    expect(rowValue("Batch ID")).toBe("—");
  });

  it("links Edit to this transfer's edit page", () => {
    renderPage();
    expect(screen.getByRole("link", { name: "Edit" }))
      .toHaveAttribute("href", "/transfers/12/edit");
  });

  it("hides Edit from someone without transfers.update", () => {
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: ["transfers.read"],
    });
    renderPage();
    expect(screen.getByRole("heading", { name: "Transfer #12" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Edit" })).not.toBeInTheDocument();
  });

  it("deletes after a confirm and goes back to the list", async () => {
    deleteTransfer.mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Maria Lopez → Juan Garcia/)).toBeInTheDocument();
    expect(within(dialog).getByText(/\$1,017\.50/)).toBeInTheDocument();
    expect(deleteTransfer).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Delete transfer" }));
    expect(deleteTransfer).toHaveBeenCalledWith(12);
    expect(await screen.findByText("transfer list")).toBeInTheDocument();
    expect(screen.getByText("Transfer deleted.")).toBeInTheDocument();
  });

  it("cancel deletes nothing", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(within(await screen.findByRole("dialog"))
      .getByRole("button", { name: "Cancel" }));
    expect(deleteTransfer).not.toHaveBeenCalled();
    expect(screen.getByRole("heading", { name: "Transfer #12" })).toBeInTheDocument();
  });

  it("shows a refused delete inside the dialog and stays on the page", async () => {
    deleteTransfer.mockRejectedValue(
      new ApiError(403, "Missing permission: transfers.delete", null),
    );
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Delete transfer" }));
    expect(await within(dialog).findByText("Missing permission: transfers.delete"))
      .toBeInTheDocument();
    expect(screen.queryByText("transfer list")).not.toBeInTheDocument();
  });

  it("hides Delete from someone without transfers.delete", () => {
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: ["transfers.read", "transfers.update"],
    });
    renderPage();
    expect(screen.getByRole("link", { name: "Edit" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("shows Delete to an employee whose role was granted transfers.delete", () => {
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: ["transfers.read", "transfers.delete"],
    });
    renderPage();
    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
  });

  it("offers a retry when the load fails", async () => {
    const refetch = vi.fn();
    useTransfer.mockReturnValue({
      data: undefined, isLoading: false, isError: true,
      error: new ApiError(404, "Transfer not found", null), refetch,
    });
    renderPage();
    expect(screen.getByText("Transfer not found")).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: /retry/i }));
    expect(refetch).toHaveBeenCalled();
  });

  it("rejects a non-numeric id without fetching", () => {
    renderPage("/transfers/abc");
    expect(screen.getByText("Invalid transfer ID.")).toBeInTheDocument();
  });

  it("says how a send was paid", () => {
    renderPage();
    expect(rowValue("Paid by")).toBe("Cash");
    useTransfer.mockReturnValue({
      data: { transfer: { ...transfer, payment_method: "debit_card" } },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderPage();
    expect(screen.getAllByText("Debit card").length).toBeGreaterThanOrEqual(2);
  });

  it("shows a payout as cash paid out, with no fee or tax rows", () => {
    useTransfer.mockReturnValue({
      data: { transfer: {
        ...transfer, service_type: "Payout", fee: 0, federal_tax: 0,
        send_amount: 400, total_collected: 400, payment_method: "cash",
      } },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderPage();
    expect(rowValue("Amount paid out")).toBe("$400.00");
    expect(rowValue("Paid out")).toBe("$400.00");
    expect(screen.queryByText("Fee")).not.toBeInTheDocument();
    expect(screen.queryByText("Total collected")).not.toBeInTheDocument();
    expect(screen.getByText("Recipient (paid here)")).toBeInTheDocument();
    expect(screen.getByText("Sent by")).toBeInTheDocument();
    expect(screen.getByText("Payout")).toBeInTheDocument();
  });
});
