// The starting department types every store has, as the server sends
// them (`/dayclose/department-types`), for tests that mock the day close
// API. Same rows as `DEFAULT_DEPARTMENT_TYPES` in
// api/Modules/DayClose/Models.
import type {
  DepartmentSuggestion, DepartmentTypeGroup, DepartmentTypeInfo,
} from "../api/dayclose";

type Seed = [string, string, DepartmentTypeInfo["group_key"], DepartmentTypeInfo["revenue_mode"], boolean, boolean];

const SEED: Seed[] = [
  ["merchandise", "Merchandise", "merchandise", "full_sale", true, true],
  ["fuel", "Fuel", "fuel", "full_sale", true, true],
  ["lottery_sell", "Lottery Sales", "lottery", "commission_only", false, false],
  ["lottery_cash", "Lottery Paid Out", "lottery", "commission_only", false, true],
  ["lotto_sell", "Lotto Sales", "lottery", "commission_only", false, false],
  ["lotto_cash", "Lotto Paid Out", "lottery", "commission_only", false, true],
  ["money_order", "Money order", "services", "pass_through", false, false],
  ["money_order_fee", "Money order fee", "services", "full_sale", false, false],
  ["money_transfer", "Money transfer", "services", "pass_through", false, false],
  ["money_transfer_fee", "Money transfer fee", "services", "full_sale", false, false],
  ["check_cash_fee", "Check cashing fee", "services", "full_sale", false, false],
  ["service", "Other service", "services", "full_sale", true, false],
  ["misc", "Misc", "misc", "full_sale", true, true],
  ["other_money", "Bills and other money", "services", "pass_through", false, false],
  ["commission_sale", "Commission sales", "services", "commission_only", true, false],
  ["money_paid_out", "Money paid out for others", "services", "pass_through", false, true],
];

const isOut = (key: string) => ["lottery_cash", "lotto_cash", "money_paid_out"].includes(key);

export const SEED_TYPES: DepartmentTypeInfo[] = SEED.map(
  ([key, name, group_key, revenue_mode, allow_tax, neg], i) => ({
    id: i + 1, key, name, group_key, revenue_mode,
    commission_rate: key === "lottery_sell" || key === "lotto_sell" ? 0.05 : null,
    takes_commission: revenue_mode !== "full_sale" && !isOut(key),
    allow_tax, allow_negative_sales: neg, sort_order: (i + 1) * 10,
    book_side: isOut(key) ? "out" : "in",
    book_line: key === "merchandise" ? "merchandise" : key === "fuel" ? "fuel_amount" : null,
  }),
);

// The five types (`DEFAULT_TYPE_GROUPS`).
export const SEED_GROUPS: DepartmentTypeGroup[] = ([
  ["merchandise", "Merchandise", "Beer, cigarettes, snacks, car wash"],
  ["lottery", "Lottery", "Scratch-offs and Lotto, sold or paid out"],
  ["services", "Service", "Money orders, money transfers, check cashing and their fees"],
  ["fuel", "Fuel", "Gas and diesel"],
  ["misc", "Misc (Other Income)", "Coupons, bottle deposits, store supplies, donations"],
] as const).map(([key, name, example], i) => ({
  id: i + 1, key, name, example, sort_order: (i + 1) * 10,
}));

/** What `/departments/suggest` answers, for the few names tests use
 *  (the server's own rules: department_guess.py). */
export function seedSuggestion(name: string): DepartmentSuggestion {
  const n = name.toLowerCase();
  const said = (
    type_group: string | null, commission_rate: number | null = null,
    is_negative_sales = false,
  ) => ({ type_group, commission_rate, is_negative_sales });
  if (/lott/.test(n)) {
    return /paid out|cashed/.test(n) ? said("lottery", null, true) : said("lottery", 0.05);
  }
  if (/money order|check cash/.test(n)) {
    return /fee/.test(n) ? said("services", 1)
      : said("services", null, /check cash/.test(n));
  }
  if (/coupon/.test(n)) return said("misc", null, true);
  return said(/phone/.test(n) ? null : "merchandise");
}

/** `useDepartmentSuggestion()` in a test: answered at once. */
export const seedSuggestionQuery = (name: string) => ({
  data: name ? seedSuggestion(name) : undefined,
  isFetching: false, isPlaceholderData: false,
});

/** What `useDepartmentTypes()` answers in a test. */
export const seedTypesQuery = () => ({
  data: { types: SEED_TYPES, groups: SEED_GROUPS },
  isLoading: false, isError: false,
});
