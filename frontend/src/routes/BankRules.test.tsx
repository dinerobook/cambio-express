import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import BankRules from "./BankRules";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { clickRowAction } from "../test/rowActions";

// Bank rules (BankSync INVARIANTS: AND conditions, first match wins
// in priority order, create may apply to existing rows, the apply
// report is {tagged, booked, locked_skipped}). Covers the page and
// the shared BankRuleForm it opens:
//   - A rule reads as a sentence; the list order IS the priority.
//   - Reorder posts the full new id order; hidden without update
//     rights and while a search filters the list.
//   - Create sends the typed conditions (dollars -> cents) and shows
//     what "apply to existing" did, including locked-day skips.
//   - Delete asks first, and a refusal is reported, not swallowed.
//   - Every control is gated on its own bank_sync.* right.
//   - No platform rule templates any more (removed 2026-12-04): no
//     Templates card, no "Use", no template request.

const refreshBank = vi.fn();
const createRule = vi.fn();
const updateRule = vi.fn();
const applyRule = vi.fn();
const reorderRules = vi.fn();
const toggleRule = vi.fn();
const deleteRule = vi.fn();
const refetch = vi.fn();
const useBankRules = vi.fn();
const useBuiltinRules = vi.fn();
const switchBuiltinRule = vi.fn();
const builtinRefetch = vi.fn();

vi.mock("../api/bankSync", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/bankSync")>();
  return {
    ...real,
    useRefreshBank: () => refreshBank,
    createRule: (...a: unknown[]) => createRule(...a),
    updateRule: (...a: unknown[]) => updateRule(...a),
    applyRule: (...a: unknown[]) => applyRule(...a),
    reorderRules: (...a: unknown[]) => reorderRules(...a),
    toggleRule: (...a: unknown[]) => toggleRule(...a),
    deleteRule: (...a: unknown[]) => deleteRule(...a),
    useBankRules: (...a: unknown[]) => useBankRules(...a),
    useBuiltinRules: () => useBuiltinRules(),
    switchBuiltinRule: (...a: unknown[]) => switchBuiltinRule(...a),
    useBankAccounts: () => ({
      data: { rows: [{ id: 7, label: "MSB ••0230" }] },
      isLoading: false, isError: false,
    }),
    useBankCategories: () => ({
      data: {
        groups: [
          {
            label: "Daily book", posts_to_daily: true,
            options: [{ slug: "check_deposit", label: "Check deposit" }],
          },
          {
            label: "Monthly P&L", posts_to_daily: false,
            options: [{ slug: "pl_mt_commission_in_bank", label: "Commissions" }],
          },
          {
            label: "Other", posts_to_daily: false,
            options: [{ slug: "bank_charge_0230", label: "Bank charge 0230" }],
          },
        ],
      },
      isLoading: false, isError: false,
    }),
  };
});

let features: string[] = [];
vi.mock("../api/account", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/account")>()),
  useSessionStatus: () => ({ data: { features } }),
}));

const baseRule = {
  priority: 100, desc_match_type: "contains", desc_match_value: "",
  sign_filter: "", amount_min_cents: null, amount_max_cents: null,
  account_filter_id: null, account_filter_label: "", auto_post: false,
  post_date_offset_days: 0, description: "", match_count: 0,
  last_matched_at: "",
};
const ruleOne = {
  ...baseRule, id: 1, enabled: true, priority: 1,
  desc_match_value: "REMOTE DEPOSIT", sign_filter: "credit",
  target_kind: "check_deposit", auto_post: true,
  description: "Remote deposits", match_count: 4,
};
const ruleTwo = {
  ...baseRule, id: 2, enabled: false, priority: 2,
  desc_match_value: "WIRE FEE", sign_filter: "debit",
  amount_min_cents: 500, target_kind: "bank_charge_0230",
  account_filter_id: 7, account_filter_label: "MSB ••0230",
};

function setRules(rows: unknown[], extra: Record<string, unknown> = {}) {
  useBankRules.mockReturnValue({
    data: { rows, total: rows.length },
    isLoading: false, isError: false, refetch, ...extra,
  });
}

const NIZARI = {
  bank_key: "nizari", bank_name: "Nizari Progressive Federal Credit Union",
  picked: true, since: "2026-12-01", transfer_words: ["PC CU TRANSFER"],
  rules: [
    { words: "REMOTE DEPOSIT FEE", msb_only: true, on: true },
    { words: "MSB W/D FEE", msb_only: false, on: false },
  ],
};

function setBuiltin(data: unknown) {
  useBuiltinRules.mockReturnValue({ data, refetch: builtinRefetch });
}

function renderPage() {
  return render(
    <ToastProvider>
      <MemoryRouter>
        <BankRules />
      </MemoryRouter>
    </ToastProvider>,
  );
}

// Rows of the rules table (a rule's row is a button that opens it).
function ruleRows() {
  return [...document.querySelectorAll<HTMLElement>("tbody tr")]
    .filter((el) => el.textContent?.includes("Categorize as"));
}

function rowFor(text: string) {
  const li = ruleRows().find((el) => el.textContent?.includes(text));
  if (!li) throw new Error(`no rule row containing ${text}`);
  return li;
}

function asRole(permissions: string[]) {
  setCurrentIdentity({ ...TEST_ADMIN, role: "employee", permissions });
}

beforeEach(() => {
  features = ["module_money_services", "module_day_close"];
  for (const fn of [
    createRule, updateRule, applyRule, reorderRules, toggleRule, deleteRule,
    refetch, useBankRules, useBuiltinRules, switchBuiltinRule, builtinRefetch,
  ]) fn.mockReset();
  builtinRefetch.mockResolvedValue({});
  switchBuiltinRule.mockResolvedValue(NIZARI);
  setBuiltin(NIZARI);
  refetch.mockResolvedValue({});
  reorderRules.mockResolvedValue({ rows: [], total: 0 });
  toggleRule.mockResolvedValue({});
  deleteRule.mockResolvedValue(undefined);
  setRules([ruleOne, ruleTwo]);
});

describe("Bank rules list", () => {
  it("reads each rule as a sentence in priority order", () => {
    renderPage();
    expect(screen.getByText("2 rules")).toBeInTheDocument();
    const first = rowFor("Remote deposits");
    expect(within(first).getByText("“REMOTE DEPOSIT”")).toBeInTheDocument();
    expect(within(first).getByText("money in")).toBeInTheDocument();
    expect(within(first).getByText("Check deposit")).toBeInTheDocument();
    expect(within(first).getByText("books on daily book")).toBeInTheDocument();
    expect(within(first).getByText("4 matches")).toBeInTheDocument();

    const second = rowFor("WIRE FEE");
    expect(within(second).getByText("money out")).toBeInTheDocument();
    expect(within(second).getByText("$5.00")).toBeInTheDocument();
    expect(within(second).getByText("Bank charge 0230")).toBeInTheDocument();
    expect(within(second).getByText("off")).toBeInTheDocument();
    expect(second).toHaveTextContent("0 matches · MSB ••0230");
    // Neither rule books, so no pill on the second.
    expect(within(second).queryByText("books on daily book")).not.toBeInTheDocument();
  });

  it("shows an empty state with no rules", () => {
    setRules([]);
    renderPage();
    expect(screen.getByText("No rules yet")).toBeInTheDocument();
  });

  it("shows a retryable error when the rules fail to load", async () => {
    setRules([], { isError: true });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: /retry|try again/i }));
    expect(refetch).toHaveBeenCalled();
  });

  it("filters by search and says when nothing matches", async () => {
    renderPage();
    const search = screen.getByLabelText("Search rules");
    await userEvent.type(search, "wire");
    expect(ruleRows()).toHaveLength(1);
    expect(screen.queryByText("Remote deposits")).not.toBeInTheDocument();
    await userEvent.clear(search);
    await userEvent.type(search, "zzz");
    expect(screen.getByText("No rules match that search.")).toBeInTheDocument();
  });
});

// Each business has its own list of names (owner, 2026-12-30).
describe("Bank rules: the lists of names", () => {
  const link = (name: string) => screen.queryByRole("link", { name });

  it("links each business's own list, and only the ones the store does", () => {
    const both = renderPage();
    expect(link("P&L categories")).toHaveAttribute("href", "/account/categories");
    expect(link("Expense categories"))
      .toHaveAttribute("href", "/account/chart-of-accounts?tab=categories");
    both.unmount();

    features = ["module_day_close"];
    const shop = renderPage();
    expect(link("P&L categories")).toBeNull();
    expect(link("Expense categories")).toBeInTheDocument();
    shop.unmount();

    features = ["module_money_services"];
    renderPage();
    expect(link("P&L categories")).toBeInTheDocument();
    expect(link("Expense categories")).toBeNull();
  });

  it("the shop's list only for who may change it", () => {
    asRole(["bank_sync.read", "bank_sync.update"]);
    renderPage();
    expect(link("Expense categories")).toBeNull();
  });
});

describe("Bank rules ordering", () => {
  it("posts the full new order when a rule moves down", async () => {
    renderPage();
    await userEvent.click(within(rowFor("Remote deposits")).getByTitle("Move down"));
    await waitFor(() => expect(reorderRules).toHaveBeenCalledWith([2, 1]));
    expect(refetch).toHaveBeenCalled();
  });

  it("posts the new order when a rule moves up, and pins the ends", async () => {
    renderPage();
    expect(within(rowFor("Remote deposits")).getByTitle("Move up")).toBeDisabled();
    expect(within(rowFor("WIRE FEE")).getByTitle("Move down")).toBeDisabled();
    await userEvent.click(within(rowFor("WIRE FEE")).getByTitle("Move up"));
    await waitFor(() => expect(reorderRules).toHaveBeenCalledWith([2, 1]));
  });

  it("reports a refused reorder", async () => {
    reorderRules.mockRejectedValue(new ApiError(409, "Rules changed, reload.", null));
    renderPage();
    await userEvent.click(within(rowFor("Remote deposits")).getByTitle("Move down"));
    expect(await screen.findByText("Rules changed, reload.")).toBeInTheDocument();
  });

  it("hides the move controls while a search filters the list", async () => {
    renderPage();
    await userEvent.type(screen.getByLabelText("Search rules"), "rule");
    expect(screen.queryByTitle("Move up")).not.toBeInTheDocument();
    expect(screen.queryByTitle("Move down")).not.toBeInTheDocument();
  });

  it("hides the move controls without bank_sync.update", () => {
    asRole(["bank_sync.read"]);
    renderPage();
    expect(ruleRows()).toHaveLength(2);
    expect(screen.queryByTitle("Move up")).not.toBeInTheDocument();
  });
});

describe("Bank rule actions", () => {
  it("applies a rule now and reports tagged / booked / locked", async () => {
    applyRule.mockResolvedValue({
      rule: ruleOne, applied: { tagged: 5, booked: 3, locked_skipped: 1 },
    });
    renderPage();
    await clickRowAction(rowFor("Remote deposits"), "Apply now");
    expect(applyRule).toHaveBeenCalledWith(1);
    expect(await screen.findByText(
      "Rule applied. 5 tagged, 3 booked on the daily book, 1 skipped (day locked).",
    )).toBeInTheDocument();
  });

  it("cannot apply a disabled rule", () => {
    renderPage();
    expect(
      within(rowFor("WIRE FEE")).getByRole("button", { name: "Apply now" }),
    ).toBeDisabled();
  });

  it("toggles a rule", async () => {
    renderPage();
    await clickRowAction(rowFor("WIRE FEE"), "Enable");
    expect(toggleRule).toHaveBeenCalledWith(2, true);
    expect(await screen.findByText("Rule enabled.")).toBeInTheDocument();
  });

  it("shows the server's reason when applying fails", async () => {
    applyRule.mockRejectedValue(new ApiError(500, "Bank feed down.", null));
    renderPage();
    await clickRowAction(rowFor("Remote deposits"), "Apply now");
    expect(await screen.findByText("Bank feed down.")).toBeInTheDocument();
  });

  it("asks before deleting, and deletes on confirm", async () => {
    renderPage();
    await clickRowAction(rowFor("Remote deposits"), "Delete");
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(/Delete rule/);
    expect(dialog).toHaveTextContent(/Transactions it already tagged keep their category/);
    expect(deleteRule).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteRule).toHaveBeenCalledWith(1));
    expect(await screen.findByText("Rule deleted.")).toBeInTheDocument();
  });

  it("keeps the rule when the delete prompt is cancelled", async () => {
    renderPage();
    await clickRowAction(rowFor("Remote deposits"), "Delete");
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(deleteRule).not.toHaveBeenCalled();
  });

  it("reports a refused delete instead of failing silently", async () => {
    deleteRule.mockRejectedValue(new ApiError(403, "Not allowed.", null));
    renderPage();
    await clickRowAction(rowFor("Remote deposits"), "Delete");
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Not allowed.")).toBeInTheDocument();
  });
});

describe("Bank rule form", () => {
  async function openCreate() {
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "+ New rule" }));
    return screen.findByRole("dialog");
  }

  it("creates a rule from the typed conditions and shows the apply result", async () => {
    createRule.mockResolvedValue({
      rule: ruleOne, applied: { tagged: 3, booked: 2, locked_skipped: 1 },
    });
    const dialog = await openCreate();
    await userEvent.type(within(dialog).getByLabelText("Description match text"), "  WIRE IN ");
    await userEvent.selectOptions(within(dialog).getByLabelText("Direction"), "credit");
    await userEvent.type(within(dialog).getByLabelText(/Amount at least/), "100.25");
    await userEvent.selectOptions(within(dialog).getByLabelText("Account"), "7");
    await userEvent.selectOptions(
      within(dialog).getByLabelText("Categorize as"), "check_deposit",
    );
    await userEvent.type(within(dialog).getByLabelText("Rule name (optional)"), "Wires");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create rule" }));

    await waitFor(() => expect(createRule).toHaveBeenCalledTimes(1));
    expect(createRule).toHaveBeenCalledWith({
      enabled: true, priority: 100,
      desc_match_type: "contains", desc_match_value: "WIRE IN",
      sign_filter: "credit",
      amount_min_cents: 10025, amount_max_cents: null,
      account_filter_id: 7,
      target_kind: "check_deposit",
      auto_post: true, post_date_offset_days: 0,
      description: "Wires", apply_to_existing: true,
    });
    expect(await screen.findByText(
      "Rule created. 3 tagged, 2 booked on the daily book, 1 skipped (day locked).",
    )).toBeInTheDocument();
    expect(refetch).toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("only offers the booking options for a daily-book category", async () => {
    const dialog = await openCreate();
    expect(within(dialog).queryByText("Also book it on the daily book")).not.toBeInTheDocument();
    await userEvent.selectOptions(
      within(dialog).getByLabelText("Categorize as"), "bank_charge_0230",
    );
    expect(within(dialog).queryByText("Also book it on the daily book")).not.toBeInTheDocument();
    await userEvent.selectOptions(
      within(dialog).getByLabelText("Categorize as"), "check_deposit",
    );
    expect(within(dialog).getByText("Also book it on the daily book")).toBeInTheDocument();
    expect(within(dialog).getByText("Book it on")).toBeInTheDocument();
  });

  it("can skip applying to existing transactions", async () => {
    createRule.mockResolvedValue({ rule: ruleOne, applied: null });
    const dialog = await openCreate();
    await userEvent.selectOptions(
      within(dialog).getByLabelText("Categorize as"), "bank_charge_0230",
    );
    await userEvent.click(
      within(dialog).getByLabelText("Apply to existing uncategorized transactions now"),
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Create rule" }));
    await waitFor(() => expect(createRule).toHaveBeenCalled());
    expect(createRule.mock.calls[0][0].apply_to_existing).toBe(false);
    expect(await screen.findByText("Rule created.")).toBeInTheDocument();
  });

  it("shows a field-level server refusal on its field", async () => {
    createRule.mockRejectedValue(new ApiError(422, "Invalid", {
      detail: { field: "amount_max_cents", message: "Max must exceed min." },
    }));
    const dialog = await openCreate();
    await userEvent.selectOptions(
      within(dialog).getByLabelText("Categorize as"), "bank_charge_0230",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Create rule" }));
    expect(await within(dialog).findByText("Max must exceed min.")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("shows a general server refusal and keeps the form open", async () => {
    createRule.mockRejectedValue(new ApiError(500, "Could not save rule.", null));
    const dialog = await openCreate();
    await userEvent.selectOptions(
      within(dialog).getByLabelText("Categorize as"), "bank_charge_0230",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Create rule" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Could not save rule.");
  });

  it("edits an existing rule through the same form", async () => {
    updateRule.mockResolvedValue({ rule: ruleOne, applied: null });
    renderPage();
    // The row opens the rule (no Edit button in its menu).
    await userEvent.click(rowFor("Remote deposits"));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText("Description match text")).toHaveValue("REMOTE DEPOSIT");
    expect(within(dialog).getByLabelText("Categorize as")).toHaveValue("check_deposit");
    // No "apply to existing" on edit.
    expect(within(dialog).queryByLabelText(/Apply to existing/)).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save rule" }));
    await waitFor(() => expect(updateRule).toHaveBeenCalledTimes(1));
    expect(updateRule.mock.calls[0][0]).toBe(1);
    expect(await screen.findByText("Rule updated.")).toBeInTheDocument();
  });
});

describe("Your bank's own rules", () => {
  it("lists the bank's rules with their switch, the day they start and the transfer words", () => {
    setCurrentIdentity(TEST_ADMIN);
    renderPage();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Bank & rules");
    expect(screen.getByText("Nizari Progressive Federal Credit Union: its own rules")).toBeInTheDocument();
    expect(screen.getByText(/They apply to bank rows from Dec 1, 2026/)).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Rule REMOTE DEPOSIT FEE" })).toBeChecked();
    expect(screen.getByRole("switch", { name: "Rule MSB W/D FEE" })).not.toBeChecked();
    expect(screen.getByText("REMOTE DEPOSIT FEE").closest("tr")).toHaveTextContent("MSB account only");
    expect(screen.getByText("PC CU TRANSFER")).toBeInTheDocument();
  });

  it("turns a rule off and on", async () => {
    setCurrentIdentity(TEST_ADMIN);
    renderPage();
    await userEvent.click(screen.getByRole("switch", { name: "Rule REMOTE DEPOSIT FEE" }));
    await waitFor(() => expect(switchBuiltinRule).toHaveBeenCalledWith("REMOTE DEPOSIT FEE", false));
    expect(builtinRefetch).toHaveBeenCalled();
    expect(await screen.findByText(/Rows it already tagged keep their tag/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: "Rule MSB W/D FEE" }));
    await waitFor(() => expect(switchBuiltinRule).toHaveBeenCalledWith("MSB W/D FEE", true));
  });

  it("reports a refused switch", async () => {
    setCurrentIdentity(TEST_ADMIN);
    switchBuiltinRule.mockRejectedValue(new ApiError(422, "That is not one of your bank's rules.", {}));
    renderPage();
    await userEvent.click(screen.getByRole("switch", { name: "Rule REMOTE DEPOSIT FEE" }));
    expect(await screen.findByText("That is not one of your bank's rules.")).toBeInTheDocument();
  });

  it("without bank_sync.update the switches are read only", () => {
    asRole(["bank_sync.read"]);
    renderPage();
    expect(screen.getByRole("switch", { name: "Rule REMOTE DEPOSIT FEE" })).toBeDisabled();
  });

  it("no bank picked: says these are the rules every store starts with", () => {
    setCurrentIdentity(TEST_ADMIN);
    setBuiltin({ ...NIZARI, picked: false, since: "" });
    renderPage();
    expect(screen.getByText("Built-in bank rules")).toBeInTheDocument();
    expect(screen.getByText(/No bank is picked in Money services yet/)).toBeInTheDocument();
  });

  it("names no Money services to a shop without them", () => {
    setCurrentIdentity(TEST_ADMIN);
    features = ["module_day_close"];
    setBuiltin({ ...NIZARI, picked: false, since: "" });
    renderPage();
    expect(screen.getByText(/^These are the rules every store starts with\./)).toBeInTheDocument();
    expect(screen.queryByText(/Money services/)).not.toBeInTheDocument();
  });

  it("a bank with no rules of its own says so", () => {
    setCurrentIdentity(TEST_ADMIN);
    setBuiltin({ ...NIZARI, bank_name: "Another bank", rules: [], transfer_words: [] });
    renderPage();
    expect(screen.getByText("This bank has no rules of its own. Add yours below.")).toBeInTheDocument();
    expect(screen.queryByRole("switch")).toBeNull();
  });
});

describe("Bank rules permissions", () => {
  it("read-only: sees rules but no create or row actions", () => {
    asRole(["bank_sync.read"]);
    renderPage();
    expect(screen.getByText("Remote deposits")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ New rule" })).not.toBeInTheDocument();
    for (const name of ["Edit", "Apply now", "Enable", "Disable", "Delete"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("update without delete: no Delete action", () => {
    asRole(["bank_sync.read", "bank_sync.update"]);
    renderPage();
    expect(screen.getAllByRole("button", { name: /^Open / })).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ New rule" })).not.toBeInTheDocument();
  });

  it("create without update: New rule only", () => {
    asRole(["bank_sync.read", "bank_sync.create"]);
    renderPage();
    expect(screen.getByRole("button", { name: "+ New rule" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Open / })).not.toBeInTheDocument();
  });
});


describe("Rule templates", () => {
  it("are gone: no Templates card and no Use button", () => {
    renderPage();
    expect(screen.queryByRole("heading", { name: "Templates" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Use template/ })).not.toBeInTheDocument();
  });
});

describe("Bank rules in Spanish", () => {
  beforeEach(() => {
    setCurrentIdentity(TEST_ADMIN);
    setRules([ruleOne, ruleTwo]);
  });

  it("the rules read as Spanish sentences", () => {
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: "Banco y reglas" })).toBeInTheDocument();
    expect(screen.getByText("2 reglas")).toBeInTheDocument();
    expect(screen.getByText("4 coincidencias")).toBeInTheDocument();
    expect(screen.getAllByText("Si").length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText("entrada de dinero").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("al menos")).toBeInTheDocument();
    expect(screen.getByText("se registra en el libro diario")).toBeInTheDocument();
    expect(screen.getByText("apagada")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["rules.", "ruleSentence.", "rule."])).toEqual([]);
  });

  it("the delete popup quotes the rule in Spanish", async () => {
    setLanguage("es");
    renderPage();
    const li = [...document.querySelectorAll<HTMLElement>("tbody tr")]
      .find((el) => el.textContent?.includes("Remote deposits"))!;
    await clickRowAction(li, "Eliminar");
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("¿Eliminar la regla «Remote deposits: si descripción contiene");
    expect(englishLeftovers(dialog, ["rules.", "rule."])).toEqual([]);
  });

  it("the offset and applied wording read in Spanish", async () => {
    setLanguage("es");
    const { postOffsetLabel, describeAppliedRule } = await import("../lib/bankRules");
    expect(postOffsetLabel(0)).toBe("La misma fecha del banco");
    expect(postOffsetLabel(-1)).toBe("1 día antes de la fecha del banco");
    expect(postOffsetLabel(2)).toBe("2 días después de la fecha del banco");
    expect(describeAppliedRule({ tagged: 5, booked: 3, locked_skipped: 1, matched: 0, maybe_in_daily_book: 0 }))
      .toBe(" 5 con categoría, 3 registrados en el libro diario, 1 omitidos (día cerrado).");
  });
});
