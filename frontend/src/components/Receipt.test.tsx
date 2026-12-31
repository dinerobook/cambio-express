import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Receipt } from "./Receipt";
import type { PosTransactionDetail } from "../api/posimport";

const line = (seq: number, amount: number, quantity = 1) => ({
  line_seq: seq, pos_code: `00${seq}`, description: `Item ${seq}`, status: "normal",
  quantity, amount, is_fuel: false, regular_price: Math.abs(amount),
  actual_price: Math.abs(amount), department_name: "", merchandise_code: "",
  entry_method: "", fuel_grade_id: "", fuel_position: "", gallons: 0,
  price_override: null, price_override_reason: "", promotion: null,
  promotion_id: "", promotion_reason: "",
});
const ticket = (lines: ReturnType<typeof line>[]) => ({
  id: 1, transaction_no: "77", register_id: "1", cashier_id: "", cashier_name: "",
  kind: "sale", detail_type: "", started_at: "2026-09-14T10:00:00", ended_at: null,
  gross: 10, net: 10, grand_total: 10, loyalty_program: "", tax: 0, lines, tenders: [],
}) as unknown as PosTransactionDetail;

const count = (label: string) => screen.getByText(label).parentElement!;

describe("<Receipt> quantities", () => {
  it("counts a returned item apart from what was sold", () => {
    render(<Receipt tx={ticket([line(1, 5, 2), line(2, -3)])} />);
    expect(count("Quantity sold")).toHaveTextContent("2");
    expect(count("Returned / paid out")).toHaveTextContent("1");
  });

  it("says nothing was sold on a ticket of returns only", () => {
    render(<Receipt tx={ticket([line(1, -3)])} />);
    expect(screen.queryByText("Quantity sold")).not.toBeInTheDocument();
    expect(count("Returned / paid out")).toHaveTextContent("1");
  });
});
