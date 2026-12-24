// The starting department types every store has, as the server sends
// them (`/dayclose/department-types`), for tests that mock the day close
// API. Same rows as `DEFAULT_DEPARTMENT_TYPES` in
// api/Modules/DayClose/Models.
import type {
  DepartmentSuggestion, DepartmentTypeGroup, DepartmentTypeInfo,
} from "../api/dayclose";

type Seed = [string, string, DepartmentTypeInfo["group_key"], DepartmentTypeInfo["revenue_mode"], boolean, boolean, boolean, boolean];

const SEED: Seed[] = [
  ["merchandise", "Merchandise", "merchandise", "full_sale", true, true, false, true],
  ["fuel", "Fuel", "fuel", "full_sale", true, true, false, false],
  ["lottery_sell", "Lottery sales", "lottery", "commission_only", false, false, false, false],
  ["lottery_cash", "Lottery cashed", "lottery_paid", "commission_only", false, false, true, false],
  ["lotto_sell", "Lotto sales", "lottery", "commission_only", false, false, false, false],
  ["lotto_cash", "Lotto cashed", "lottery_paid", "commission_only", false, false, true, false],
  ["money_order", "Money order", "services", "pass_through", false, false, false, false],
  ["money_order_fee", "Money order fee", "fees", "full_sale", false, false, false, false],
  ["money_transfer", "Money transfer", "services", "pass_through", false, false, false, false],
  ["money_transfer_fee", "Money transfer fee", "fees", "full_sale", false, false, false, false],
  ["check_cash_fee", "Check cashing fee", "fees", "full_sale", false, false, false, false],
  ["service", "Other service", "fees", "full_sale", true, false, false, false],
  ["misc", "Misc", "merchandise", "full_sale", true, false, true, false],
  ["other_money", "Bills and other money", "services", "pass_through", false, false, false, false],
  ["commission_sale", "Commission sales", "merchandise", "commission_only", true, false, false, false],
  ["money_paid_out", "Money paid out for others", "services", "pass_through", false, false, true, false],
];

const isOut = (key: string) => ["lottery_cash", "lotto_cash", "money_paid_out"].includes(key);

export const SEED_TYPES: DepartmentTypeInfo[] = SEED.map(
  ([key, name, group_key, revenue_mode, allow_tax, inv, neg, margin], i) => ({
    id: i + 1, key, name, group_key, revenue_mode,
    commission_rate: key === "lottery_sell" || key === "lotto_sell" ? 0.05 : null,
    takes_commission: revenue_mode !== "full_sale" && !isOut(key),
    allow_tax, default_track_inventory: inv, allow_negative_sales: neg,
    enable_margin: margin, sort_order: (i + 1) * 10, department_count: 0,
    active_department_count: 0,
    book_side: isOut(key) ? "out" : "in",
    book_line: key === "merchandise" ? "merchandise" : key === "fuel" ? "fuel_amount" : null,
  }),
);

// What a type's Daily book line may be (`book_lines()`).
export const SEED_BOOK_LINES: string[] = [
  "merchandise", "taxable_sales", "non_taxable_sales", "sales_tax",
  "fuel_amount", "pay_ins", "safe_loan", "cards", "gas_pos_cards",
  "house_account", "paid_out_purchases", "safe_drop",
];

// The starting groups (`DEFAULT_TYPE_GROUPS`).
export const SEED_GROUPS: DepartmentTypeGroup[] = ([
  ["merchandise", "Store sales", "Food, drinks, tobacco, car wash"],
  ["fuel", "Gas", "Gas and diesel"],
  ["lottery", "Lottery or Lotto sold", "Scratch and Lotto tickets"],
  ["lottery_paid", "Lottery or Lotto prizes paid", "You paid a winner"],
  ["services", "Money for others", "Money orders, money transfers, bills"],
  ["fees", "Fees we keep", "Money order fee, check fee, ATM"],
] as const).map(([key, name, example], i) => ({
  id: i + 1, key, name, example, sort_order: (i + 1) * 10,
  type_count: SEED_TYPES.filter((x) => x.group_key === key).length,
}));

/** What `/departments/suggest` answers, for the few names tests use
 *  (the server's own rules: department_guess.py). */
export function seedSuggestion(name: string): DepartmentSuggestion {
  const n = name.toLowerCase();
  const game = n.includes("lotto") ? "lotto" : "lottery";
  const by_way = /lott/.test(n) ? { in: `${game}_sell`, out: `${game}_cash` }
    : /money order/.test(n) ? { in: "money_order", out: "money_paid_out" }
      : /check cash/.test(n) ? { in: "check_cash_fee", out: "money_paid_out" }
        : /phone/.test(n) ? { in: "other_money", out: "money_paid_out" }
          : { in: "merchandise", out: "misc" };
  const department_type = /phone|coupon/.test(n) ? null
    : /check cash/.test(n) ? by_way.out
    : /lott/.test(n) && /paid out|cashed/.test(n) ? by_way.out : by_way.in;
  return { department_type, by_way };
}

/** `useDepartmentSuggestion()` in a test: answered at once. */
export const seedSuggestionQuery = (name: string) => ({
  data: name ? seedSuggestion(name) : undefined,
  isFetching: false, isPlaceholderData: false,
});

/** What `useDepartmentTypes()` answers in a test. */
export const seedTypesQuery = () => ({
  data: { types: SEED_TYPES, groups: SEED_GROUPS, book_lines: SEED_BOOK_LINES },
  isLoading: false, isError: false,
});
