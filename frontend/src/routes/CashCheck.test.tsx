import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { useQuery } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import CashCheck from "./CashCheck";
import type {
  CheckCompanyDetail, CheckCustomerDetail, CheckReview,
} from "../api/checkCashing";
import { OfacCheckDialog } from "../components/OfacCheck";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
import { englishLeftovers } from "../test/i18n";
import { renderRoute, signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";

// Check cashing → Cash a check (api/Modules/CheckCashing/INVARIANTS.md
// "Cash a check"): the check's numbers find the company, its regulars
// pick the customer, the review decides what must be ticked or
// approved, the fee can be changed, and the payout asks first. A
// refusal is saved with its reason. Someone who may only look sees it
// all disabled. Pictures of the check's two sides are saved first and
// sent with it; the customer's photo and ID show for comparison. In
// Spanish too.

const api = vi.hoisted(() => ({
  useCheckDevice: vi.fn(),
  switchOffCheckDevice: vi.fn(),
  useCompanyLookup: vi.fn(),
  useCheckReview: vi.fn(),
  useCheckCompanies: vi.fn(),
  useCheckCustomers: vi.fn(),
  useCheckCompany: vi.fn(),
  useCheckCustomer: vi.fn(),
  useCompanyCustomers: vi.fn(),
  useCheckActivity: vi.fn(),
  cashCheck: vi.fn(),
  saveCtrDetails: vi.fn(),
  decideOfac: vi.fn(),
  saveCustomerDob: vi.fn(),
  createCheckCompany: vi.fn(),
  createCheckCustomer: vi.fn(),
  uploadCheckPicture: vi.fn(),
  useCheckPictureBlob: vi.fn(),
}));

vi.mock("../api/checkCashing", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/checkCashing")>()),
  ...api,
}));

const CASHIER = ["check_cashing.create", "check_cashing.read", "check_cashing.update"];
const MANAGER = [...CASHIER, "check_cashing_manage.update"];

function signIn(permissions: string[]) {
  signInAs({ permissions: [...TEST_ADMIN.permissions, ...permissions] });
}

const ok = <T,>(data: T) => ({
  data, isLoading: false, isError: false, error: null, isFetching: false,
  isSuccess: data !== undefined, refetch: vi.fn(),
});

const company = {
  id: 3, name: "Acme Payroll", routing_number: "021000021", account_number: "123456789",
  address: "", phone: "", status: "normal", status_reason: "", fee_kind: null,
  fee_value: null, notes: "", home_store_name: "",
} as CheckCompanyDetail;

const customer = {
  id: 7, full_name: "Ana Ruiz", dob: null, phone_country: "+1",
  phone_number: "3055550142", address: "", status: "normal", status_reason: "",
  fee_kind: null, fee_value: null, notes: "", home_store_name: "",
  tin_type: "", tin_masked: "", occupation: "", city: "", state: "", zip_code: "",
  country: "US", gender: "", ctr_missing: ["dob", "tin", "occupation"],
  ids: [{ id: 11, id_type: "drivers_license", id_number: "D1234567", issuer: "TX",
    expires_on: "2030-01-01", expired: false }],
} as CheckCustomerDetail;

function review(items: CheckReview["items"] = []): CheckReview {
  return {
    fee: { kind: "percent", value: 2, fee: 10, source: "store", base_applied: false },
    items, today_count: 0, today_total: 0,
  };
}

const item = (code: string, level: CheckReview["items"][number]["level"]) => ({
  code, level, count: null, amount: null, day: null, fields: [] as string[],
  hits: [] as CheckReview["items"][number]["hits"],
});

let reviewData: CheckReview;

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  api.useCheckDevice.mockReturnValue(ok({
    state: "this", name: "Front counter", activated_at: "2026-11-09T10:00:00Z",
    activated_by: "Admin", last_seen_at: "2026-11-09T10:00:00Z",
  }));
  signIn(MANAGER);
  reviewData = review();
  api.useCompanyLookup.mockImplementation((routing: string, account: string) => ok(
    routing.length === 9 && account
      ? { company: routing === company.routing_number ? company : null }
      : undefined,
  ));
  api.useCheckReview.mockImplementation((_body: unknown, enabled: boolean) => (
    ok(enabled ? reviewData : undefined)
  ));
  api.useCheckCompanies.mockReturnValue(ok({ rows: [], total: 0, page: 1, total_pages: 1 }));
  api.useCheckCustomers.mockReturnValue(ok({
    rows: [{ id: 7, full_name: "Ana Ruiz", phone_country: "+1", phone_number: "",
      id_summary: "••••4567", has_expired_id: false, status: "normal", home_store_name: "" }],
    total: 1, page: 1, total_pages: 1,
  }));
  api.useCheckCompany.mockImplementation((id?: number) => ok(id ? { company } : undefined));
  api.useCheckCustomer.mockImplementation((id?: number) => ok(id ? { customer } : undefined));
  api.useCompanyCustomers.mockImplementation((id?: number) => ok(id ? {
    rows: [{ id: 7, full_name: "Ana Ruiz", status: "normal", checks: 4, last_day: "2026-11-02" }],
  } : undefined));
  api.useCheckActivity.mockReturnValue(ok({ stats: [], recent: [] }));
  api.useCheckPictureBlob.mockImplementation((id?: number | null) => (
    ok(id != null ? new Blob(["x"], { type: "image/jpeg" }) : undefined)
  ));
  URL.createObjectURL = vi.fn(() => "blob:picture");
  URL.revokeObjectURL = vi.fn();
});

async function fillCheck(amount = "500") {
  await userEvent.type(screen.getByLabelText("Routing number"), "021000021");
  await userEvent.type(screen.getByLabelText("Account number"), "123456789");
  await userEvent.type(screen.getByLabelText("Check number"), "1001");
  await userEvent.type(screen.getByLabelText(/^Check amount/), amount);
}

async function pickRegular() {
  await userEvent.click(await screen.findByRole("button", { name: /Ana Ruiz/ }));
  await screen.findByRole("link", { name: "Ana Ruiz" });
  // The review follows the typing after the 300 ms pause; wait until
  // it has the customer too, so a field typed next is not re-synced
  // by a late review mid-typing.
  await waitFor(() => expect(api.useCheckReview).toHaveBeenLastCalledWith(
    expect.objectContaining({ customer_id: 7 }), true,
  ));
  await screen.findByText(/Suggested|Sugerida/);
}

const cashButton = () => screen.getByRole("button", { name: "Cash check" });

describe("cash a check", () => {
  it("finds the company by the check's numbers and picks a regular", async () => {
    renderRoute(<CashCheck />);
    expect(screen.getByRole("heading", { name: "Cash a check" })).toBeInTheDocument();
    await fillCheck();
    expect(await screen.findByRole("link", { name: "Acme Payroll" }))
      .toHaveAttribute("href", "/check-cashing/companies/3");
    expect(screen.getByText(/4 checks/)).toBeInTheDocument();
    await pickRegular();
    expect(screen.getByText("D1234567")).toBeInTheDocument();
  });

  it("pays after asking, with the suggested fee", async () => {
    api.cashCheck.mockResolvedValue({ check: {} });
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    await waitFor(() => expect(screen.getByTestId("cash-to-pay")).toHaveTextContent("$490.00"));
    expect(screen.getByText(/Suggested \$10\.00, the store's default fee/)).toBeInTheDocument();
    await waitFor(() => expect(cashButton()).toBeEnabled());
    await userEvent.click(cashButton());
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Pay \$490\.00 in cash to Ana Ruiz/)).toBeInTheDocument();
    expect(api.cashCheck).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cash check" }));
    await waitFor(() => expect(api.cashCheck).toHaveBeenCalledWith({
      customer_id: 7, company_id: 3, check_number: "1001", check_date: null,
      amount: 500, fee: 10, acknowledged: [], decision: "cash", reason: "", micr: "",
      picture_ids: [],
    }));
    expect(await screen.findByText("Paid $490.00 to Ana Ruiz.")).toBeInTheDocument();
    // Ready for the next check.
    expect(screen.getByLabelText("Routing number")).toHaveValue("");
  });

  it("says what is next and takes the cashier there with Enter", async () => {
    api.cashCheck.mockResolvedValue({ check: {} });
    renderRoute(<CashCheck />);
    const next = () => document.querySelector("[data-step]");
    expect(next()).toHaveTextContent("Next: scan the check.");
    await userEvent.type(
      screen.getByRole("textbox", { name: "MICR line" }), "T021000021T 123456789U 1001{Enter}");
    // The numbers are in: the amount is what is missing.
    await waitFor(() => expect(screen.getByLabelText(/^Check amount/)).toHaveFocus());
    expect(next()).toHaveTextContent("Next: type the check amount.");
    await userEvent.keyboard("500{Enter}");
    // The company was found by its numbers, so the customer is next.
    const search = screen.getByLabelText(/^Find a customer/);
    await waitFor(() => expect(search).toHaveFocus());
    expect(next()).toHaveTextContent("Next: find or add the customer.");
    await userEvent.keyboard("Ana");
    await screen.findByRole("button", { name: /••••4567/ });
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(cashButton()).toHaveFocus());
    expect(next()).toHaveTextContent("Ready. Press Enter or Cash check.");
    await userEvent.keyboard("{Enter}");
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(
      within(dialog).getByRole("button", { name: "Cash check" })).toHaveFocus());
    expect(api.cashCheck).not.toHaveBeenCalled();
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(api.cashCheck).toHaveBeenCalledTimes(1));
  });

  it("never picks among several people by itself", async () => {
    const [ana] = api.useCheckCustomers().data.rows;
    api.useCheckCustomers.mockReturnValue(ok({
      rows: [ana, { ...ana, id: 8, full_name: "Ana Rueda" }], total: 2, page: 1, total_pages: 1,
    }));
    renderRoute(<CashCheck />);
    await userEvent.type(screen.getByLabelText(/^Find a customer/), "Ana");
    await screen.findByRole("button", { name: /Ana Rueda/ });
    await userEvent.keyboard("{Enter}");
    expect(screen.getByLabelText(/^Find a customer/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("adds the name nobody has with Enter", async () => {
    renderRoute(<CashCheck />);
    await userEvent.type(screen.getByLabelText(/^Find a company/), "PD Electric");
    await screen.findByText(/No match/);
    await userEvent.keyboard("{Enter}");
    const dialog = await screen.findByRole("dialog", { name: "New company" });
    expect(within(dialog).getByLabelText("Company name")).toHaveValue("PD Electric");
  });

  it("stops at the review: a warning is ticked before paying", async () => {
    reviewData = review([{ ...item("cashed_today", "warn"), count: 1, amount: 300 }]);
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "I checked this" })).toHaveFocus());
    expect(document.querySelector("[data-step]"))
      .toHaveTextContent("Next: read the review and tick each warning.");
  });

  it("says when no fee is set, and only a manager gets the way to set it", async () => {
    reviewData = { ...review(), fee: { ...review().fee!, value: 0, fee: 0 } };
    const { unmount } = renderRoute(<CashCheck />);
    await userEvent.type(screen.getByLabelText(/^Find a customer/), "Ana");
    await userEvent.click(await screen.findByRole("button", { name: /Ana Ruiz/ }));
    expect(await screen.findByText(/No fee is set/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set your fees" }))
      .toHaveAttribute("href", "/check-cashing/settings");
    unmount();
    signIn(CASHIER);
    renderRoute(<CashCheck />);
    await userEvent.type(screen.getByLabelText(/^Find a customer/), "Ana");
    await userEvent.click(await screen.findByRole("button", { name: /Ana Ruiz/ }));
    expect(await screen.findByText(/No fee is set/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Set your fees" })).not.toBeInTheDocument();
  });

  it("fills the check from a typed MICR line and saves the line", async () => {
    api.cashCheck.mockResolvedValue({ check: {} });
    renderRoute(<CashCheck />);
    const box = screen.getByRole("textbox", { name: "MICR line" });
    expect(box).toHaveFocus();
    await userEvent.type(box, "T021000021T 123456789U 1001{Enter}");
    expect(screen.getByLabelText("Routing number")).toHaveValue("021000021");
    expect(screen.getByLabelText("Account number")).toHaveValue("123456789");
    expect(screen.getByLabelText("Check number")).toHaveValue("1001");
    await userEvent.type(screen.getByLabelText(/^Check amount/), "500");
    await pickRegular();
    await waitFor(() => expect(cashButton()).toBeEnabled());
    await userEvent.click(cashButton());
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cash check" }));
    await waitFor(() => expect(api.cashCheck).toHaveBeenCalledWith(expect.objectContaining({
      check_number: "1001", micr: "T021000021T 123456789U 1001",
    })));
    // The next check starts at the MICR box again.
    await waitFor(() => expect(screen.getByRole("textbox", { name: "MICR line" })).toHaveFocus());
  });

  it("scans in the Check Desk app: numbers and both pictures", async () => {
    api.uploadCheckPicture
      .mockResolvedValueOnce({ id: 55, kind: "check_front", width: 1, height: 1, size_bytes: 1 })
      .mockResolvedValueOnce({ id: 56, kind: "check_back", width: 1, height: 1, size_bytes: 1 });
    const listeners = new Set<(e: { data: unknown }) => void>();
    (window as unknown as { chrome: unknown }).chrome = { webview: {
      postMessage(m: { type: string; id: number }) {
        const reply = m.type === "scanner.status" ? { ok: true, status: "ready" } : {
          ok: true, micr: { raw: "T021000021T 123456789U 1001", routing: "021000021",
            account: "123456789", number: "1001", amount_cents: null },
          front: "RlJPTlQ=", back: "QkFDSw==",
        };
        window.setTimeout(() => listeners.forEach((fn) => fn({
          data: { type: "scanner.reply", id: m.id, ...reply } })), 0);
      },
      addEventListener: (_: string, fn: (e: { data: unknown }) => void) => listeners.add(fn),
      removeEventListener: (_: string, fn: (e: { data: unknown }) => void) => listeners.delete(fn),
    } };
    try {
      renderRoute(<CashCheck />);
      // The button shows the moment the app says "ready"; the focus lands
      // in an effect just after, so wait for the focus itself.
      const scanButton = await screen.findByRole("button", { name: "Scan check" });
      await waitFor(() => expect(scanButton).toHaveFocus());
      await userEvent.keyboard("{Enter}");
      await waitFor(() => expect(screen.getByLabelText("Routing number")).toHaveValue("021000021"));
      expect(screen.getByLabelText("Check number")).toHaveValue("1001");
      await waitFor(() => expect(api.uploadCheckPicture).toHaveBeenCalledTimes(2));
      expect(api.uploadCheckPicture).toHaveBeenCalledWith({ kind: "check_front", content_base64: "RlJPTlQ=" });
      expect(api.uploadCheckPicture).toHaveBeenCalledWith({ kind: "check_back", content_base64: "QkFDSw==" });
      expect(await screen.findByRole("link", { name: "Acme Payroll" })).toBeInTheDocument();
    } finally {
      delete (window as unknown as { chrome?: unknown }).chrome;
    }
  });

  it("lets the cashier change the fee, never above the check", async () => {
    renderRoute(<CashCheck />);
    await fillCheck("50");
    await pickRegular();
    const fee = screen.getByLabelText(/^Fee/);
    await userEvent.clear(fee);
    await userEvent.type(fee, "4");
    await waitFor(() => expect(screen.getByTestId("cash-to-pay")).toHaveTextContent("$46.00"));
    await userEvent.clear(fee);
    await userEvent.type(fee, "60");
    expect(await screen.findByText("The fee cannot be more than the check.")).toBeInTheDocument();
    await waitFor(() => expect(cashButton()).toBeDisabled());
  });

  it("wants every warning ticked", async () => {
    reviewData = review([
      { ...item("cashed_today", "warn"), count: 1, amount: 300 },
      item("first_check", "info"),
    ]);
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    expect(screen.getByText("Already cashed 1 check today for $300.00.")).toBeInTheDocument();
    expect(screen.getByText("First check from this company.")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 350));
    expect(cashButton()).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "I checked this" }));
    await waitFor(() => expect(cashButton()).toBeEnabled());
  });

  it("puts the worst first: a block before a note", async () => {
    reviewData = review([item("first_check", "info"), item("customer_blocked", "block")]);
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    const texts = screen.getAllByText(/This customer is blocked|First check/).map((n) => n.textContent);
    expect(texts[0]).toBe("This customer is blocked.");
    await new Promise((r) => setTimeout(r, 350));
    expect(cashButton()).toBeDisabled();
  });

  it("stops a check over the CTR line until the customer's CTR details are in", async () => {
    reviewData = review([
      { ...item("ctr_due", "info"), amount: 10_500 },
      { ...item("ctr_details", "block"), fields: ["tin", "occupation"] },
    ]);
    renderRoute(<CashCheck />);
    await fillCheck("10700");
    await pickRegular();
    expect(screen.getByText(/reaches \$10,500.00/)).toBeInTheDocument();
    expect(screen.getByText("The CTR needs: SSN or ITIN, Occupation.")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 350));
    expect(cashButton()).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Add CTR details" }));
    expect(await screen.findByRole("dialog", { name: "CTR details for Ana Ruiz" })).toBeInTheDocument();
  });

  it("gives no CTR details button without the right to edit a customer", async () => {
    signIn(["check_cashing.create", "check_cashing.read"]);
    reviewData = review([{ ...item("ctr_details", "block"), fields: ["tin"] }]);
    renderRoute(<CashCheck />);
    await fillCheck("10700");
    await pickRegular();
    expect(screen.getByText("The CTR needs: SSN or ITIN.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add CTR details" })).not.toBeInTheDocument();
  });

  const hit = {
    uid: 101, kind: "individual" as const, name: "RUIZ FICTICIA, Ana", aliases: ["LA PRUEBA, Ana"],
    programs: "SDNTK", remarks: "DOB 10 Dec 1970; POB Testville.", same_name: true,
  };

  /** The review as the page reads it: asked again after an answer. */
  function liveReview() {
    api.useCheckReview.mockImplementation((_body: unknown, enabled: boolean) => (
      useQuery({ queryKey: ["check-cashing", "review"], queryFn: () => reviewData, enabled })
    ));
  }

  it("has a manager compare a name on the OFAC list, one entry at a time", async () => {
    liveReview();
    const second = { ...hit, uid: 102, name: "RUIZ INVENTADA, Ana", aliases: [] };
    reviewData = review([{ ...item("customer_ofac_review", "block"), count: 2, hits: [hit, second] }]);
    api.decideOfac.mockImplementation(async () => {
      const left = reviewData.items[0]?.hits.slice(1) ?? [];
      reviewData = review(left.length
        ? [{ ...item("customer_ofac_review", "block"), count: 1, hits: left }] : []);
      return { row: {} };
    });
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    await new Promise((r) => setTimeout(r, 350));
    expect(cashButton()).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Compare" }));
    const dialog = await screen.findByRole("dialog", { name: "OFAC check: Ana Ruiz" });
    for (const text of [hit.name, "LA PRUEBA, Ana", hit.remarks, "SDNTK", "Names left to compare: 2."]) {
      expect(within(dialog).getByText(text, { exact: false })).toBeInTheDocument();
    }
    const notSame = within(dialog).getByRole("button", { name: "Not the same" });
    expect(notSame).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText(/^What you compared/), " Younger ");
    await userEvent.click(notSame);
    await waitFor(() => expect(api.decideOfac).toHaveBeenCalledWith({
      party: "customer", party_id: 7, entry_uid: 101, decision: "not_same", note: "Younger",
    }));
    expect(await within(dialog).findByText(second.name)).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText(/^What you compared/), "Younger");
    await userEvent.click(within(dialog).getByRole("button", { name: "Not the same" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(cashButton()).toBeEnabled());
  });

  it("clears a name by itself once the customer's date of birth is on file", async () => {
    signIn(CASHIER);
    liveReview();
    reviewData = review([{ ...item("customer_ofac_review", "block"), count: 1, hits: [hit] }]);
    api.saveCustomerDob.mockImplementation(async () => { reviewData = review(); return {}; });
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    await waitFor(() => expect(screen.getByRole("button", { name: "Compare" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Compare" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText(/^Add the date of birth/), { target: { value: "1985-04-12" } });
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(api.saveCustomerDob).toHaveBeenCalledWith(customer, "1985-04-12");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(cashButton()).toBeEnabled());
  });

  it("says what to do when a manager answers it is the same one", async () => {
    liveReview();
    reviewData = review([{ ...item("company_ofac_review", "block"), count: 1, hits: [hit] }]);
    api.decideOfac.mockImplementation(async () => {
      reviewData = review([{ ...item("company_ofac_match", "block"), hits: [hit] }]);
      return { row: {} };
    });
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    await waitFor(() => expect(screen.getByRole("button", { name: "Compare" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Compare" }));
    const dialog = await screen.findByRole("dialog", { name: "OFAC check: Acme Payroll" });
    await userEvent.type(within(dialog).getByLabelText(/^What you compared/), "Same address");
    await userEvent.click(within(dialog).getByRole("button", { name: "Same one" }));
    expect(api.decideOfac).toHaveBeenCalledWith(expect.objectContaining({
      party: "company", party_id: 3, decision: "same",
    }));
    const stop = await screen.findByText(/Do not cash this check/);
    expect(within(stop.closest('[role="dialog"]') as HTMLElement)
      .getByRole("link", { name: "How to reach OFAC" }))
      .toHaveAttribute("href", "https://ofac.treasury.gov/ofac-compliance-hotline");
    expect(screen.queryByRole("button", { name: "Same one" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(cashButton()).toBeDisabled();
  });

  it("keeps the OFAC popup open with the server's refusal", async () => {
    reviewData = review([{ ...item("customer_ofac_review", "block"), count: 1, hits: [hit] }]);
    api.decideOfac.mockRejectedValue(new ApiError(404, "This name is not on the list any more.", {}));
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    await waitFor(() => expect(screen.getByRole("button", { name: "Compare" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Compare" }));
    await userEvent.type(await screen.findByLabelText(/^What you compared/), "Younger");
    await userEvent.click(screen.getByRole("button", { name: "Not the same" }));
    expect(await screen.findByText("This name is not on the list any more.")).toBeInTheDocument();
  });

  it("lets a cashier look at the OFAC entry but not answer, in Spanish too", async () => {
    signIn(CASHIER);
    reviewData = review([{ ...item("customer_ofac_review", "block"), count: 1, hits: [hit] }]);
    const { unmount } = renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    await waitFor(() => expect(screen.getByRole("button", { name: "Compare" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Compare" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(hit.name)).toBeInTheDocument();
    expect(within(dialog).getByText(/Only a manager can answer/)).toBeInTheDocument();
    for (const name of ["Same one", "Not the same"]) {
      expect(within(dialog).queryByRole("button", { name })).not.toBeInTheDocument();
    }
    unmount();
    setLanguage("es");
    for (const code of ["customer_ofac_review", "customer_ofac_match"]) {
      const view = renderRoute(
        <OfacCheckDialog
          item={{ ...item(code, "block"), hits: [hit, hit] }} customerId={7} companyId={3}
          canDecide={code.endsWith("match")} canEdit onClose={() => {}} onSame={() => {}}
        />,
      );
      expect(englishLeftovers(document.body, ["checkCashing."])).toEqual([]);
      view.unmount();
    }
  });

  it("says when the OFAC list is missing or old, to be ticked", async () => {
    reviewData = review([
      item("ofac_unchecked", "warn"), { ...item("ofac_old_list", "warn"), day: "2026-12-20" },
    ]);
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    expect(screen.getByText(/names were not checked/)).toBeInTheDocument();
    expect(screen.getByText(/last updated on Dec 20, 2026/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Compare" })).not.toBeInTheDocument();
    for (const box of screen.getAllByRole("checkbox", { name: "I checked this" })) {
      await userEvent.click(box);
    }
    await waitFor(() => expect(cashButton()).toBeEnabled());
  });

  it("needs a manager for an approval", async () => {
    signIn(CASHIER);
    reviewData = review([{ ...item("duplicate", "approve"), day: "2026-11-01" }]);
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    expect(screen.getByText(/already cashed on Nov 1, 2026/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Manager approves" })).toBeDisabled();
    expect(await screen.findByText(/A manager must approve this check/)).toBeInTheDocument();
    expect(cashButton()).toBeDisabled();
  });

  it("asks a manager to approve a customer or company with an unpaid bad check", async () => {
    signIn(CASHIER);
    reviewData = review([
      { ...item("customer_bad_check", "approve"), count: 1, amount: 525 },
      { ...item("company_bad_check", "approve"), count: 2, amount: 900 },
    ]);
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    expect(screen.getByText("Has unpaid bad checks: 1, $525.00 owed.")).toBeInTheDocument();
    expect(screen.getByText("Bad checks from this company not paid back: 2, $900.00."))
      .toBeInTheDocument();
    expect(cashButton()).toBeDisabled();
  });

  it("lets a manager approve by ticking", async () => {
    reviewData = review([item("daily_limit", "approve")]);
    api.cashCheck.mockResolvedValue({ check: {} });
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    await userEvent.click(screen.getByRole("checkbox", { name: "Manager approves" }));
    await waitFor(() => expect(cashButton()).toBeEnabled());
    await userEvent.click(cashButton());
    await userEvent.click(within(await screen.findByRole("dialog"))
      .getByRole("button", { name: "Cash check" }));
    await waitFor(() => expect(api.cashCheck).toHaveBeenCalledWith(
      expect.objectContaining({ acknowledged: ["daily_limit"] }),
    ));
  });

  it("shows the server's refusal inside the popup", async () => {
    api.cashCheck.mockRejectedValue(new ApiError(409, "Tick the warnings first: duplicate.", {}));
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    await waitFor(() => expect(cashButton()).toBeEnabled());
    await userEvent.click(cashButton());
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cash check" }));
    expect(await within(dialog).findByText("Tick the warnings first: duplicate."))
      .toBeInTheDocument();
  });

  it("saves a refusal with its reason", async () => {
    reviewData = review([item("customer_blocked", "block")]);
    api.cashCheck.mockResolvedValue({ check: {} });
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    await userEvent.click(screen.getByRole("button", { name: "Do not accept" }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Do not accept" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Why not?"), "Altered amount");
    await userEvent.click(confirm);
    await waitFor(() => expect(api.cashCheck).toHaveBeenCalledWith(expect.objectContaining({
      decision: "decline", reason: "Altered amount", fee: 0,
    })));
    expect(await screen.findByText("Saved as not accepted.")).toBeInTheDocument();
  });

  it("adds an unknown company with the check's numbers", async () => {
    api.createCheckCompany.mockResolvedValue({ company: { ...company, id: 9 } });
    renderRoute(<CashCheck />);
    await userEvent.type(screen.getByLabelText("Routing number"), "111000025");
    await userEvent.type(screen.getByLabelText("Account number"), "5555");
    expect(await screen.findByText(/No company on file has these/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "New company" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/routing 111000025 and account ••••5555/)).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText("Company name"), "PD Electric");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add company" }));
    await waitFor(() => expect(api.createCheckCompany).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "PD Electric", routing_number: "111000025", account_number: "5555",
      }),
    ));
    expect(await screen.findByRole("link", { name: "Acme Payroll" })).toBeInTheDocument();
  });

  it("finds a customer by search or adds one with an ID", async () => {
    api.createCheckCustomer.mockResolvedValue({ customer: { ...customer, id: 8 } });
    renderRoute(<CashCheck />);
    await userEvent.type(screen.getByLabelText(/^Find a customer/), "Ana");
    expect(await screen.findByRole("button", { name: /Ana Ruiz/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "New customer" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText("Full name")).toHaveValue("Ana");
    const add = within(dialog).getByRole("button", { name: "Add customer" });
    expect(add).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("ID number"), "D99");
    await userEvent.click(add);
    await waitFor(() => expect(api.createCheckCustomer).toHaveBeenCalledWith(
      expect.objectContaining({
        full_name: "Ana", ids: [expect.objectContaining({ id_number: "D99" })],
      }),
    ));
  });

  it("saves the check's pictures first and sends them with it", async () => {
    api.uploadCheckPicture
      .mockResolvedValueOnce({ id: 55, kind: "check_front", width: 1200, height: 520, size_bytes: 9 })
      .mockResolvedValueOnce({ id: 56, kind: "check_back", width: 1200, height: 520, size_bytes: 9 });
    api.cashCheck.mockResolvedValue({ check: {} });
    renderRoute(<CashCheck />);
    const file = () => new File(["pic"], "check.jpg", { type: "image/jpeg" });
    await userEvent.upload(screen.getByLabelText("Picture file for Front of the check"), file());
    await waitFor(() => expect(api.uploadCheckPicture).toHaveBeenCalledWith({
      kind: "check_front", content_base64: btoa("pic"),
    }));
    expect(await screen.findByRole("button", { name: "Show Front of the check large" }))
      .toBeInTheDocument();
    await userEvent.upload(screen.getByLabelText("Picture file for Back of the check"), file());
    await screen.findByRole("button", { name: "Show Back of the check large" });
    await fillCheck();
    await pickRegular();
    await waitFor(() => expect(cashButton()).toBeEnabled());
    await userEvent.click(cashButton());
    await userEvent.click(within(await screen.findByRole("dialog"))
      .getByRole("button", { name: "Cash check" }));
    await waitFor(() => expect(api.cashCheck).toHaveBeenCalledWith(
      expect.objectContaining({ picture_ids: [55, 56] }),
    ));
    // Cleared for the next check.
    await waitFor(() => expect(screen.getAllByText("No picture")).toHaveLength(2));
  });

  it("shows why a picture was refused", async () => {
    api.uploadCheckPicture.mockRejectedValue(
      new ApiError(409, "Send a JPEG, PNG or WebP picture.", {}),
    );
    renderRoute(<CashCheck />);
    await userEvent.upload(
      screen.getByLabelText("Picture file for Front of the check"),
      new File(["x"], "c.jpg", { type: "image/jpeg" }),
    );
    expect(await screen.findByText("Send a JPEG, PNG or WebP picture.")).toBeInTheDocument();
  });

  it("shows the customer's photo and ID beside the check", async () => {
    api.useCheckCustomer.mockImplementation((id?: number) => ok(id ? {
      customer: {
        ...customer, photo_picture_id: 81,
        ids: [{ ...customer.ids[0], front_picture_id: 82, back_picture_id: null }],
      },
    } : undefined));
    renderRoute(<CashCheck />);
    await fillCheck();
    await pickRegular();
    expect(screen.getByRole("button", { name: "Show Customer photo large" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show Front of Driver license large" }))
      .toBeInTheDocument();
    expect(api.useCheckPictureBlob).toHaveBeenCalledWith(81);
  });

  it("is view only without the right to cash", () => {
    signIn(["check_cashing.read"]);
    renderRoute(<CashCheck />);
    expect(screen.getByText(/You can look but not cash checks/)).toBeInTheDocument();
    expect(screen.getByLabelText("Routing number")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Cash check" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Do not accept" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Camera" })[0]).toBeDisabled();
  });

  it("is in Spanish", async () => {
    setLanguage("es");
    reviewData = review([item("ctr_due", "info")]);
    renderRoute(<CashCheck />);
    expect(screen.getByRole("heading", { name: "Cambiar un cheque" })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Número de ruta"), "021000021");
    await userEvent.type(screen.getByLabelText("Número de cuenta"), "123456789");
    await userEvent.type(screen.getByLabelText(/^Monto del cheque/), "12000");
    await screen.findByRole("link", { name: "Acme Payroll" });
    await pickRegular();
    expect(englishLeftovers(document.body, ["checkCashing."])).toEqual([]);
  });
});
