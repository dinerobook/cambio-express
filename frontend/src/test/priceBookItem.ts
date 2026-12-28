import type { PriceBookItem, ScanLookup } from "../api/catalog";

/** A price book item as the server sends it. */
export const ITEM: PriceBookItem = {
  id: 9, pos_code: "012345678905", name: "Cola 12oz", receipt_name: "",
  department_id: 2, department_name: "Drinks", category_id: null,
  category_name: "", price_group_id: null, price_group_name: "",
  vendor_id: null, vendor_name: "", item_number: "", size: "12oz",
  unit_of_measure: "each", price: 1.99, price_required: false,
  return_price: null, cost: 0.85, case_size: 24, case_cost: 20.4,
  case_discount: null, case_rebate: null, margin_goal: null,
  is_taxable: null, is_ebt: null, is_discountable: null, min_age: null,
  nacs_code: null, taxed: true, quantity_allowed: true,
  quantity_required: false, linked_item_id: null, linked_item_code: "",
  linked_item_name: "", is_for_sale: true, source: "manual", product_id: 3,
  stock_min: null, pack_of_item_id: null, pack_of_code: "",
  pack_of_name: "", pack_units: null, register_price: null,
  price_to_check: false,
};

/** What a scan answers: by default a real barcode nobody has added. */
export function scanOf(over: Partial<ScanLookup> = {}): ScanLookup {
  return {
    code: "049000006346", kind: "gtin", note: "", item: null, product: null,
    register_item: null,
    ...over,
  };
}
