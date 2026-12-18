// The starting department types every store has, as the server sends
// them (`/dayclose/department-types`), for tests that mock the day close
// API. Same rows as `DEFAULT_DEPARTMENT_TYPES` in
// api/Modules/DayClose/Models.
import type { DepartmentTypeGroup, DepartmentTypeInfo } from "../api/dayclose";

type Seed = [string, string, DepartmentTypeInfo["group_key"], DepartmentTypeInfo["revenue_mode"], boolean, boolean, boolean, boolean];

const SEED: Seed[] = [
  ["merchandise", "Merchandise", "merchandise", "full_sale", true, true, false, true],
  ["fuel", "Fuel", "fuel", "full_sale", true, true, false, false],
  ["lottery_sell", "Lottery sales", "lottery", "commission_only", false, false, false, false],
  ["lottery_cash", "Lottery cashed", "lottery", "commission_only", false, false, true, false],
  ["lotto_sell", "Lotto sales", "lottery", "commission_only", false, false, false, false],
  ["lotto_cash", "Lotto cashed", "lottery", "commission_only", false, false, true, false],
  ["money_order", "Money order", "services", "pass_through", false, false, false, false],
  ["money_order_fee", "Money order fee", "services", "full_sale", false, false, false, false],
  ["money_transfer", "Money transfer", "services", "pass_through", false, false, false, false],
  ["money_transfer_fee", "Money transfer fee", "services", "full_sale", false, false, false, false],
  ["check_cash_fee", "Check cashing fee", "services", "full_sale", false, false, false, false],
  ["service", "Other service", "services", "full_sale", true, false, false, false],
  ["misc", "Misc", "misc", "full_sale", true, false, true, false],
];

export const SEED_TYPES: DepartmentTypeInfo[] = SEED.map(
  ([key, name, group_key, revenue_mode, allow_tax, inv, neg, margin], i) => ({
    id: i + 1, key, name, group_key, revenue_mode, commission_rate: null,
    allow_tax, default_track_inventory: inv, allow_negative_sales: neg,
    enable_margin: margin, sort_order: (i + 1) * 10, department_count: 0,
    active_department_count: 0,
    book_side: key === "lottery_cash" || key === "lotto_cash" ? "out" : "in",
    book_line: key === "merchandise" ? "merchandise" : key === "fuel" ? "fuel_amount" : null,
  }),
);

// What a type's Daily book line may be (`book_lines()`).
export const SEED_BOOK_LINES: string[] = [
  "merchandise", "taxable_sales", "non_taxable_sales", "sales_tax",
  "fuel_amount", "pay_ins", "safe_loan", "cards", "gas_pos_cards",
  "house_account", "paid_out_purchases", "safe_drop",
];

// The five starting groups (`DEFAULT_TYPE_GROUPS`).
export const SEED_GROUPS: DepartmentTypeGroup[] = (
  [["merchandise", "Merchandise"], ["fuel", "Fuel"], ["lottery", "Lottery"],
    ["services", "Services"], ["misc", "Misc"]] as const
).map(([key, name], i) => ({
  id: i + 1, key, name, sort_order: (i + 1) * 10,
  type_count: SEED_TYPES.filter((x) => x.group_key === key).length,
}));

/** What `useDepartmentTypes()` answers in a test. */
export const seedTypesQuery = () => ({
  data: { types: SEED_TYPES, groups: SEED_GROUPS, book_lines: SEED_BOOK_LINES },
  isLoading: false, isError: false,
});
