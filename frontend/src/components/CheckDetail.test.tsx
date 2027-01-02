import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { RecentChecks } from "./CheckActivity";
import type { CashedCheckRow } from "../api/checkCashing";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
import { englishLeftovers } from "../test/i18n";
import { renderRoute } from "../test/renderRoute";

// One check's popup (CheckCashing INVARIANTS "Correct and delete"):
// what may be done comes from the server's can_* on the row, a check
// is corrected in a form that starts from it, and deleting asks first.

const api = vi.hoisted(() => ({
  updateCheck: vi.fn(),
  deleteCheck: vi.fn(),
  useCheckCustomers: vi.fn(),
  useCheckCompanies: vi.fn(),
  useCheckPictureBlob: vi.fn(),
}));

vi.mock("../api/checkCashing", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/checkCashing")>()),
  ...api,
}));

const ok = <T,>(data: T) => ({
  data, isLoading: false, isError: false, error: null, isFetching: false, refetch: vi.fn(),
});

const row: CashedCheckRow = {
  id: 40, store_name: "Main St", store_day: "2026-11-11", created_at: "2026-11-11T15:00:00Z",
  customer_id: 7, customer_name: "Persona Prueba", company_id: 3, company_name: "Acme Payroll",
  check_number: "1001", check_date: null, amount: 500, fee: 10, cash: 490, status: "cashed",
  reason: "", void_reason: "", cashier_name: "Maria", warnings: [], approved: false,
  can_void: false, can_report_bad: false, bad_check: null, can_edit: true, can_delete: true, ofac_list_at: "",
};

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  api.useCheckPictureBlob.mockReturnValue(ok(undefined));
  api.useCheckCompanies.mockReturnValue(ok(undefined));
  api.useCheckCustomers.mockImplementation((_q: unknown, on: boolean) => ok(on ? {
    rows: [{ id: 8, full_name: "Otra Persona", id_summary: "", status: "normal" }],
  } : undefined));
});

async function open(over: Partial<CashedCheckRow> = {}) {
  renderRoute(<RecentChecks rows={[{ ...row, ...over }]} other="company" />);
  await userEvent.click(screen.getByRole("button", { name: /^(Open the|Abrir el)/ }));
  return screen.findByRole("dialog");
}

async function openEdit(over: Partial<CashedCheckRow> = {}) {
  const dialog = await open(over);
  await userEvent.click(within(dialog).getByRole("button", { name: "Edit" }));
  return screen.findByRole("dialog", { name: "Edit check" });
}

async function money(box: HTMLElement, value: string) {
  await userEvent.clear(box);
  await userEvent.type(box, value);
}

describe("one check", () => {
  it("shows no Edit or Delete the server did not allow", async () => {
    const dialog = await open({ can_edit: false, can_delete: false });
    expect(within(dialog).getByText("$490.00")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("corrects the customer and the money, and says what the cash becomes", async () => {
    api.updateCheck.mockResolvedValue({ check: row });
    const dialog = await openEdit();
    await userEvent.click(within(dialog).getByRole("button", { name: "Change Persona Prueba" }));
    await userEvent.type(within(dialog).getByRole("searchbox"), "otra");
    await userEvent.click(await within(dialog).findByRole("button", { name: /Otra Persona/ }));
    await money(within(dialog).getByLabelText("Check amount"), "600");
    expect(within(dialog).getByText(/\$490.00 before, \$590.00 now/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.updateCheck).toHaveBeenCalledWith(40, {
      customer_id: 8, company_id: 3, check_number: "1001", check_date: null, amount: 600, fee: 10,
    }));
    expect(await screen.findByText("Check saved.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("keeps the form open with the server's refusal", async () => {
    api.updateCheck.mockRejectedValue(new ApiError(409, "This check is on a filed CTR.", {}));
    const dialog = await openEdit();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await within(dialog).findByText("This check is on a filed CTR.")).toBeInTheDocument();
  });

  it("does not save a fee above the check", async () => {
    const dialog = await openEdit();
    await money(within(dialog).getByLabelText("Check amount"), "5");
    expect(within(dialog).getByRole("button", { name: "Save changes" })).toBeDisabled();
  });

  it("asks no fee of a check that was not accepted", async () => {
    const dialog = await openEdit({ status: "declined", fee: 0, cash: 0, reason: "Altered" });
    expect(within(dialog).queryByLabelText("Fee")).not.toBeInTheDocument();
  });

  it("deletes for good only after asking, and says why it could not", async () => {
    api.deleteCheck
      .mockRejectedValueOnce(new ApiError(409, "Remove the payments first.", {}))
      .mockResolvedValueOnce({ ok: true });
    const dialog = await open();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    const ask = await screen.findByRole("dialog", { name: "Delete this check for good?" });
    expect(api.deleteCheck).not.toHaveBeenCalled();
    await userEvent.click(within(ask).getByRole("button", { name: "Delete" }));
    expect(await within(ask).findByText("Remove the payments first.")).toBeInTheDocument();
    await userEvent.click(within(ask).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Check deleted.")).toBeInTheDocument();
    expect(api.deleteCheck).toHaveBeenLastCalledWith(40);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("is in Spanish", async () => {
    setLanguage("es");
    const dialog = await open();
    expect(englishLeftovers(document.body, ["checkCashing."])).toEqual([]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Editar" }));
    await screen.findByRole("dialog", { name: "Editar cheque" });
    expect(englishLeftovers(document.body, ["checkCashing."])).toEqual([]);
  });
});
