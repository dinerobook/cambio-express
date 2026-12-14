import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ReturnCheckFormModal } from "./ReturnCheckFormModal";
import ReturnCheckBatchForm from "../routes/ReturnCheckBatchForm";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";

// A new returned check starts with the store's default fee (Store
// settings → Money services, owner 2026-12-14). The person can still
// change it; $0 = no default, as before the setting.

const FEE = "Return check fee (optional)";
const EMPTY_BATCHES = { rows: [], total: 0, page: 1, total_pages: 1 };

function serve(fee: number) {
  return mockFetch({
    "GET /api/v2/return-checks/defaults": { body: { return_check_fee: fee } },
    "GET /api/v2/return-checks/batches": { body: EMPTY_BATCHES },
    "POST /api/v2/return-checks": { status: 201, body: { id: 1 } },
  });
}

const feeValue = (el: HTMLElement) => Number((el as HTMLInputElement).value);

describe("Add returned check → default fee", () => {
  it("fills the store's default fee", async () => {
    serve(25);
    renderRoute(<ReturnCheckFormModal onClose={() => {}} />);
    const fee = screen.getByRole("textbox", { name: FEE });
    await waitFor(() => expect(feeValue(fee)).toBe(25));
  });

  it("starts at $0 when the store has no default", async () => {
    const calls = serve(0);
    renderRoute(<ReturnCheckFormModal onClose={() => {}} />);
    await waitFor(() => expect(callsTo(calls, "GET /api/v2/return-checks/defaults")).toHaveLength(1));
    expect(feeValue(screen.getByRole("textbox", { name: FEE }))).toBe(0);
  });

  it("never asks for defaults without the Add returned check box", async () => {
    signInAs({ ...TEST_ADMIN, permissions: ["return_checks.read"] });
    const calls = serve(25);
    renderRoute(<ReturnCheckFormModal onClose={() => {}} />);
    await screen.findByRole("textbox", { name: FEE });
    expect(callsTo(calls, "GET /api/v2/return-checks/defaults")).toHaveLength(0);
    expect(feeValue(screen.getByRole("textbox", { name: FEE }))).toBe(0);
  });
});

describe("Returned-check batch → default fee", () => {
  it("fills every check's fee, the added ones too, without an unsaved change", async () => {
    serve(15);
    renderRoute(<ReturnCheckBatchForm />);
    await waitFor(() => expect(feeValue(screen.getAllByRole("textbox", { name: FEE })[0])).toBe(15));
    await userEvent.click(screen.getByRole("button", { name: "+ Add another check" }));
    const fees = screen.getAllByRole("textbox", { name: FEE });
    expect(fees).toHaveLength(2);
    expect(feeValue(fees[1])).toBe(15);
  });

  it("does not count the default as an unsaved change", async () => {
    serve(15);
    renderRoute(<ReturnCheckBatchForm />);
    await waitFor(() => expect(feeValue(screen.getAllByRole("textbox", { name: FEE })[0])).toBe(15));
    expect(screen.queryByText("Unsaved changes")).toBeNull();
  });
});
