import type { MessageKey } from "../i18n";

// The example days the public pages show, one per kind of store
// (components/DayExample.tsx). Made-up figures, labelled "Example
// day" on screen; the line names are the ones the daily books use.
// Integer cents. Totals and the over / short are worked out by
// `dayTotals`, the way the book does it (Out minus In), never typed.

/** Where a figure comes from: the register's day close, the closing
 *  cash of the day before, the store's own transfers, or a person. */
export type FigureSource = "register" | "yesterday" | "transfers" | "typed";

export interface ExampleLine {
  label: MessageKey;
  cents: number;
  from: FigureSource;
}

export interface ExampleDay {
  key: "cstore" | "gas" | "grocery" | "msb";
  label: MessageKey;
  /** What is particular to this kind of store's day. */
  note: MessageKey;
  moneyIn: ExampleLine[];
  moneyOut: ExampleLine[];
}

export const SOURCE_LABELS: Record<FigureSource, MessageKey> = {
  register: "site.from.register",
  yesterday: "site.from.yesterday",
  transfers: "site.from.transfers",
  typed: "site.from.typed",
};

export const EXAMPLE_DAYS: ExampleDay[] = [
  {
    key: "cstore",
    label: "site.day.cstore",
    note: "site.day.cstoreNote",
    moneyIn: [
      { label: "sb.opening_balance", cents: 50_000, from: "yesterday" },
      { label: "sb.taxable_sales", cents: 218_460, from: "register" },
      { label: "sb.non_taxable_sales", cents: 131_245, from: "register" },
      { label: "sb.sales_tax", cents: 18_023, from: "register" },
      { label: "site.line.lotterySales", cents: 64_000, from: "register" },
    ],
    moneyOut: [
      { label: "sb.cards", cents: 290_611, from: "register" },
      { label: "sb.paid_out_purchases", cents: 14_850, from: "register" },
      { label: "site.line.lotteryPaid", cents: 27_500, from: "typed" },
      { label: "sb.closing_cash", cents: 148_982, from: "typed" },
    ],
  },
  {
    key: "gas",
    label: "site.day.gas",
    note: "site.day.gasNote",
    moneyIn: [
      { label: "sb.opening_balance", cents: 80_000, from: "yesterday" },
      { label: "sb.fuel_sales", cents: 641_238, from: "register" },
      { label: "sb.taxable_sales", cents: 192_640, from: "register" },
      { label: "sb.non_taxable_sales", cents: 110_475, from: "register" },
      { label: "sb.sales_tax", cents: 15_893, from: "register" },
    ],
    moneyOut: [
      { label: "sb.gas_pos_cards", cents: 523_890, from: "register" },
      { label: "sb.cards", cents: 267_132, from: "register" },
      { label: "sb.paid_out_purchases", cents: 21_200, from: "register" },
      { label: "sb.closing_cash", cents: 228_024, from: "typed" },
    ],
  },
  {
    key: "grocery",
    label: "site.day.grocery",
    note: "site.day.groceryNote",
    moneyIn: [
      { label: "sb.opening_balance", cents: 60_000, from: "yesterday" },
      { label: "sb.non_taxable_sales", cents: 529_684, from: "register" },
      { label: "sb.taxable_sales", cents: 141_820, from: "register" },
      { label: "sb.sales_tax", cents: 11_700, from: "register" },
    ],
    moneyOut: [
      { label: "sb.cards", cents: 398_455, from: "register" },
      { label: "sb.ebt", cents: 186_210, from: "register" },
      { label: "sb.paid_out_purchases", cents: 34_025, from: "register" },
      { label: "sb.closing_cash", cents: 124_164, from: "typed" },
    ],
  },
  {
    key: "msb",
    label: "site.day.msb",
    note: "site.day.msbNote",
    moneyIn: [
      { label: "site.line.openingBalance", cents: 120_000, from: "yesterday" },
      { label: "site.line.transfers", cents: 864_000, from: "transfers" },
      { label: "daily.moneyOrders", cents: 115_000, from: "typed" },
      { label: "daily.billPayments", cents: 38_650, from: "typed" },
    ],
    moneyOut: [
      { label: "site.line.checksCashed", cents: 241_500, from: "typed" },
      { label: "site.line.cashDrops", cents: 750_000, from: "typed" },
      { label: "site.line.closingCash", cents: 146_150, from: "typed" },
    ],
  },
];

const sum = (lines: ExampleLine[]) => lines.reduce((n, l) => n + l.cents, 0);

export function dayTotals(day: ExampleDay) {
  const moneyIn = sum(day.moneyIn);
  const moneyOut = sum(day.moneyOut);
  return { moneyIn, moneyOut, overShort: moneyOut - moneyIn };
}
