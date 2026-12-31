import { afterEach, describe, expect, it } from "vitest";

import type { RetailPLLine } from "../api/retailPl";
import { setLanguage } from "../i18n";
import { byName, lineName } from "./retailPl";

const line = (
  key: string, name: string, amount_cents: number, source: RetailPLLine["source"],
): RetailPLLine => ({ key, name, amount_cents, source, count: 0, auto_cents: null });

afterEach(() => setLanguage("en"));

describe("the Retail P&L's lines", () => {
  it("reads lines of one name as one", () => {
    // Owner, 2026-12-30: "Rent" as a Custom field, on the Expenses tab
    // and from the bank is one Rent, where its first line stood.
    const groups = byName([
      line("line:5", "Rent", 50_000, "book"),
      line("rec_2", "Power", 30_000, "bank"),
      line("rec_1", " rent ", 200_000, "typed"),
      line("rec_1", "Rent", -1_000, "bank"),
    ]);
    expect(groups.map((g) => [g.name, g.cents, g.lines.length])).toEqual([
      ["Rent", 249_000, 3], ["Power", 30_000, 1],
    ]);
    // A part is read on its own: the same name in Other income is not
    // in the expenses' list, so it never joins them.
    expect(byName([line("line:9", "Rent", 7_000, "book")])[0].cents).toBe(7_000);
  });

  it("joins a kind of ours with the same word of the store's", () => {
    const groups = byName([
      line("lottery", "", 100, "typed"), line("line:3", "Lottery commission", 50, "book"),
    ]);
    expect(groups).toHaveLength(1);
    expect(groups[0].cents).toBe(150);
  });

  it("names what is ours in the person's language", () => {
    setLanguage("es");
    expect(lineName("goods", "")).toBe("Mercancía comprada para la tienda");
    expect(lineName("bank_charges", "")).toBe("Cargos bancarios");
    expect(lineName("rec_4", "Rent")).toBe("Rent");
    expect(lineName("pl_credit_card_fees", "Credit card fees")).not.toBe("Credit card fees");
    expect(lineName("pl_credit_card_fees", "Card machine")).toBe("Card machine");
  });
});
