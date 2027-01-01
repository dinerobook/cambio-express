import type { InvoiceDetail, InvoiceLineRow, InvoiceRow } from "../api/catalog";

/** A purchase invoice in the list, as the server sends it. */
export const invoiceRow = (over: Partial<InvoiceRow> = {}): InvoiceRow => ({
  id: 5, vendor_id: 3, vendor_name: "Coca-Cola Bottling",
  invoice_number: "INV-77", invoice_date: "2026-10-01", due_date: null,
  tax: 0, total: 40.8, paper_total: 40.8, status: "open", paid_how: "",
  paid_on: null, check_number: "", paid_from_register: false, notes: "",
  line_count: 1, new_items: 0, entered_by: "Ana", updated_at: "2026-10-01T18:00:00", verified_at: null,
  verified_by: "", was_verified: false, ...over,
});

/** Two cases of 24 colas at $20.40 (the item of test/priceBookItem). */
export const invoiceLine = (over: Partial<InvoiceLineRow> = {}): InvoiceLineRow => ({
  id: 1, item_id: 9, item_name: "Cola 12oz", item_pos_code: "012345678905",
  item_case_size: 24, item_case_cost: 20.4, item_case_discount: null,
  item_cost: 0.85, item_price: 1.99, item_margin_goal: null,
  item_price_group_id: null, item_price_group_name: "",
  item_pack_of_item_id: null, item_pack_units: null,
  description: "", new_code: "", new_department_id: null, new_price: null,
  buy_unit: "case", units_per_case: 24, is_return: false, store_use: false, in_stock: false, quantity: 2,
  unit_cost: 20.4, discount: 0, line_total: 40.8, ...over,
});

export const invoiceDetail = (over: Partial<InvoiceDetail> = {}): InvoiceDetail => ({
  ...invoiceRow(), lines: [invoiceLine()], in_bank: null, ...over,
});
