import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import TransactionDetail from "./TransactionDetail";
import { ApiError } from "../lib/api";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { visit } from "../lib/places";

// A ticket where the cashier voided a $500 item and then rang a
// $12 one. The void must be VISIBLE (that is the point of the
// page) and must not appear in any total (that is the trap).
let detailOverride: Record<string, unknown> = {};
const detailData = () => ({ transaction: { ...detail.transaction, ...detailOverride } });
const detail = {
  transaction: {
    id: 42,
    business_date: "2025-12-08",
    source_file: "PJR340251209133139277539.xml",
    kind: "sale",
    register_id: "1",
    cashier_id: "3",
    cashier_name: "",
    detail_type: "",
    till_id: "0318",
    transaction_no: "8946",
    event_sequence_id: "7",
    started_at: null,
    ended_at: null,
    receipt_at: null,
    outside: false,
    training_mode: false,
    offline: false,
    suspended: false,
    gross: 12,
    net: 12,
    tax: 0,
    grand_total: 12,
    has_voided_line: true,
    superseded: false,
    superseded_by_id: null,
    prepay_voided: false,
    loyalty_program: "",
    linked_reason: "",
    linked_transaction_no: "",
    linked_id: null,
    lines: [
      {
        line_seq: 1,
        status: "cancel",
        pos_code: "111111111111",
        description: "VOIDED PREMIUM ITEM",
        entry_method: "scan",
        merchandise_code: "10",
        department_name: "Grocery",
        quantity: 1,
        amount: 500,
        actual_price: 500,
        regular_price: 500,
        is_fuel: false,
        fuel_grade_id: "",
        fuel_position: "",
        gallons: 0,
        promotion_id: "",
        promotion_reason: "",
        promotion: null,
        price_override: null,
        price_override_reason: "",
      },
      {
        line_seq: 2,
        status: "normal",
        pos_code: "222222222222",
        description: "COFFEE LARGE",
        entry_method: "scan",
        merchandise_code: "10",
        department_name: "Grocery",
        quantity: 1,
        amount: 12,
        actual_price: 12,
        regular_price: 12,
        is_fuel: false,
        fuel_grade_id: "",
        fuel_position: "",
        gallons: 0,
        promotion_id: "",
        promotion_reason: "",
        promotion: null,
        price_override: null,
        price_override_reason: "",
      },
    ],
    tenders: [
      {
        code: "cash", sub_code: "generic", amount: 12,
        is_change: false, status: "normal", card_brand: "",
      },
    ],
  },
};

vi.mock("../api/posimport", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/posimport")>()),
  useTransaction: () => queryOverride ?? ({
    data: detailData(), isLoading: false, isError: false,
  }),
}));

// A whole query result in place of the ticket (a failed load).
let queryOverride: Record<string, unknown> | null = null;

function Here() {
  const { pathname, search } = useLocation();
  return <p>At {pathname}{search}</p>;
}

function renderDetail(entries: string[] = ["/transactions/42"]) {
  for (const [i, entry] of entries.entries()) {
    const [path, search] = entry.split("?");
    visit(path, search ? `?${search}` : "", i === 0 ? "start" : "step");
  }
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <MemoryRouter initialEntries={entries} initialIndex={entries.length - 1}>
      <QueryClientProvider client={qc}>
        <Routes>
          <Route path="/transactions/:id" element={<TransactionDetail />} />
          <Route path="*" element={<Here />} />
        </Routes>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

describe("TransactionDetail — leaving and a re-read ticket", () => {
  afterEach(() => { queryOverride = null; });

  it("goes back to the list as it was left", async () => {
    renderDetail(["/transactions?tab=refund&page=3", "/transactions/42"]);
    await userEvent.click(screen.getAllByRole("button", { name: "Back to transactions" })[0]);
    expect(await screen.findByText("At /transactions?tab=refund&page=3")).toBeInTheDocument();
  });

  it("opens the list when the page was opened from a link", async () => {
    renderDetail();
    await userEvent.click(screen.getAllByRole("button", { name: "Back to transactions" })[0]);
    expect(await screen.findByText("At /transactions")).toBeInTheDocument();
  });

  it("says a ticket whose day was booked again is gone, with no Retry", async () => {
    queryOverride = {
      data: undefined, isLoading: false, isError: true,
      error: new ApiError(404, "Transaction not found", {}), refetch: vi.fn(),
    };
    renderDetail(["/transactions?q=coffee", "/transactions/42"]);
    expect(screen.getByText(/This transaction was re-read from the register/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Back to transactions" }));
    expect(await screen.findByText("At /transactions?q=coffee")).toBeInTheDocument();
  });

  it("still offers a Retry when the load failed for another reason", () => {
    queryOverride = {
      data: undefined, isLoading: false, isError: true,
      error: new ApiError(500, "", {}), refetch: vi.fn(),
    };
    renderDetail();
    expect(screen.getByText("Couldn't load this transaction.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});

describe("TransactionDetail", () => {
  it("shows the voided line rather than hiding it", () => {
    renderDetail();
    expect(screen.getByText("VOIDED PREMIUM ITEM")).toBeInTheDocument();
    // Struck out at the price it rang at, once.
    expect(screen.getAllByText("$500.00").length).toBe(1);
    expect(screen.getByText("Void")).toBeInTheDocument();
    expect(screen.getByText("Voided qty")).toBeInTheDocument();
  });

  it("names each line's scan code and department, and how it was paid", () => {
    renderDetail();
    expect(screen.getByText("222222222222")).toBeInTheDocument();
    expect(screen.getAllByText(/Grocery/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Cash")).toBeInTheDocument();
  });

  it("flags an item sold below its regular price", () => {
    detailOverride = {
      lines: [{
        ...detail.transaction.lines[1], actual_price: 10, amount: 10, regular_price: 12,
      }],
    };
    renderDetail();
    expect(screen.getByText("Regular $12.00")).toBeInTheDocument();
    detailOverride = {};
  });

  it("shows a cashier by name and a drawer opened with no sale", () => {
    detailOverride = {
      kind: "other", detail_type: "NoSale", cashier_name: "Noel",
      lines: [], tenders: [], has_voided_line: false, grand_total: 0,
    };
    renderDetail();
    expect(screen.getAllByText("No sale").length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText("Noel (#3)").length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText("Subtotal")).not.toBeInTheDocument();
    detailOverride = {};
  });

  it("says a whole voided ticket is not counted", () => {
    detailOverride = { kind: "void", has_voided_line: false };
    renderDetail();
    expect(screen.getByText(/The whole transaction was voided/)).toBeInTheDocument();
    detailOverride = {};
  });

  it("keeps the voided amount out of every total", () => {
    renderDetail();
    // Items subtotal and ticket total are both $12 — the $500 void
    // contributes to neither. If a regression summed cancelled
    // lines this would read $512.
    expect(screen.getAllByText("$12.00").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText("$512.00")).not.toBeInTheDocument();
  });

  it("says plainly that a void is excluded", () => {
    renderDetail();
    expect(
      screen.getByText(/One item was voided on this transaction/),
    ).toBeInTheDocument();
  });

  it("shows the register provenance", () => {
    renderDetail();
    expect(screen.getByText("Till")).toBeInTheDocument();
    expect(screen.getByText("0318")).toBeInTheDocument();
    expect(
      screen.getByText("PJR340251209133139277539.xml"),
    ).toBeInTheDocument();
  });

  it("reads in Spanish, kind and flags included", () => {
    detailOverride = { kind: "refund", outside: true };
    setLanguage("es");
    renderDetail();
    expect(screen.getByRole("heading", { name: "Transacción 8946" })).toBeInTheDocument();
    // The pill in the header and the stamp on the receipt.
    expect(screen.getAllByText("devolución")).toHaveLength(2);
    expect(screen.getByText("pago en la bomba")).toBeInTheDocument();
    expect(screen.getByText(/Se anuló un artículo en esta transacción/)).toBeInTheDocument();
    expect(screen.getByText("Efectivo")).toBeInTheDocument();
    expect(screen.getByText("Cant. vendida")).toBeInTheDocument();
    expect(screen.getByText("Anulado")).toBeInTheDocument();
    expect(screen.getByText("Cajón")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["posTx."])).toEqual([]);
    detailOverride = {};
  });

  it("says a superseded prepay deposit is not counted", () => {
    detailOverride = { superseded: true, superseded_by_id: 43 };
    renderDetail();
    expect(screen.getByText("superseded")).toBeInTheDocument();
    expect(screen.getByText(/Part of a fuel prepay/)).toBeInTheDocument();
    expect(screen.getByText(/not counted in any total/)).toBeInTheDocument();
    detailOverride = {};
  });

  it("names the deposit a prepay completion restates", () => {
    detailOverride = {
      linked_reason: "fuelPrepay", linked_transaction_no: "1475", linked_id: 41,
    };
    renderDetail();
    expect(screen.getByText(/Completes the fuel prepay rung on transaction/)).toBeInTheDocument();
    expect(screen.getByText("1475")).toBeInTheDocument();
    expect(screen.queryByText("superseded")).not.toBeInTheDocument();
    detailOverride = {};
  });

  it("does not call a void completion the ticket that counts", () => {
    detailOverride = {
      kind: "void", linked_reason: "fuelPrepay", linked_transaction_no: "1475", linked_id: 41,
    };
    renderDetail();
    expect(screen.queryByText(/Completes the fuel prepay/)).not.toBeInTheDocument();
    detailOverride = {};
  });

  it("reads the prepay notes in Spanish", () => {
    detailOverride = { superseded: true, superseded_by_id: 43 };
    setLanguage("es");
    renderDetail();
    expect(screen.getByText("reemplazado")).toBeInTheDocument();
    expect(screen.getByText(/Parte de un prepago de gasolina/)).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["posTx."])).toEqual([]);
    setLanguage("en");
    detailOverride = {};
  });

  it("shows a line's promotion and keyed price in plain words", () => {
    const line = detail.transaction.lines[1];
    detailOverride = {
      has_voided_line: false,
      lines: [
        {
          ...line, description: "JUICE", amount: 4, regular_price: 3.49,
          promotion_id: "13937", promotion_reason: "managerPromotion",
          promotion: -2.98,
        },
        {
          ...line, line_seq: 3, description: "COLA", amount: 2.99,
          regular_price: 3.49, price_override: 2.99,
          price_override_reason: "managerPromotion",
        },
      ],
    };
    renderDetail();
    expect(screen.getByText("Promotion -$2.98 (manager promotion)")).toBeInTheDocument();
    expect(screen.getByText("Price changed from $3.49 to $2.99")).toBeInTheDocument();
    // The keyed price says it once: no second "Regular" flag.
    expect(screen.queryByText("Regular $3.49")).not.toBeInTheDocument();
    detailOverride = {};
  });

  it("names a loyalty reward by its program and a card by its brand", () => {
    detailOverride = {
      loyalty_program: "CARTZIE",
      tenders: [
        { code: "loyaltyOffer", sub_code: "generic", amount: 1, is_change: false, status: "normal", card_brand: "" },
        { code: "creditCards", sub_code: "generic", amount: 11, is_change: false, status: "normal", card_brand: "AMEX" },
      ],
    };
    renderDetail();
    expect(screen.getByText("Loyalty reward (Cartzie)")).toBeInTheDocument();
    expect(screen.getByText("Credit card · AMEX")).toBeInTheDocument();
    detailOverride = {};
  });

  it("calls a loyaltyOffer with no program just a loyalty reward", () => {
    detailOverride = {
      tenders: [
        { code: "loyaltyOffer", sub_code: "generic", amount: 1, is_change: false, status: "normal", card_brand: "" },
      ],
    };
    renderDetail();
    expect(screen.getByText("Loyalty reward")).toBeInTheDocument();
    detailOverride = {};
  });

  it("says a voided prepay handed all the money back", () => {
    detailOverride = {
      kind: "void", has_voided_line: false, prepay_voided: true,
      linked_reason: "fuelPrepay", linked_transaction_no: "1475", linked_id: 41,
    };
    renderDetail();
    expect(screen.getAllByText("Prepay voided — money returned").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/got all the money back/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the prepay transaction" })).toBeInTheDocument();
    expect(screen.queryByText(/The whole transaction was voided/)).not.toBeInTheDocument();
    detailOverride = {};
  });

  it("reads the new words in Spanish", () => {
    const line = detail.transaction.lines[1];
    detailOverride = {
      superseded: true, superseded_by_id: 43, prepay_voided: true,
      loyalty_program: "CARTZIE",
      lines: [{
        ...line, promotion_reason: "loyaltyDiscount", promotion: -1.48,
        price_override: 2.99,
      }],
      tenders: [
        { code: "loyaltyOffer", sub_code: "generic", amount: 1, is_change: false, status: "normal", card_brand: "" },
        { code: "creditCards", sub_code: "generic", amount: 11, is_change: false, status: "normal", card_brand: "AMEX" },
      ],
    };
    setLanguage("es");
    renderDetail();
    expect(screen.getAllByText("Prepago anulado — dinero devuelto").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Promoción -$1.48 (descuento de lealtad)")).toBeInTheDocument();
    expect(screen.getByText("Precio cambiado de $12.00 a $2.99")).toBeInTheDocument();
    expect(screen.getByText("Recompensa de lealtad (Cartzie)")).toBeInTheDocument();
    expect(screen.getByText("Tarjeta de crédito · AMEX")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["posTx."])).toEqual([]);
    setLanguage("en");
    detailOverride = {};
  });

  it("shows a ticket kind it does not know as sent", () => {
    detailOverride = { kind: "layaway" };
    renderDetail();
    expect(screen.getAllByText("layaway").length).toBeGreaterThanOrEqual(1);
    detailOverride = {};
  });
});
