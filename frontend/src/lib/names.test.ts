import { describe, expect, it } from "vitest";

import { en } from "../i18n/en";
import { es } from "../i18n/es";
import type { MessageKey } from "../i18n";

// Owner, 2026-12-31: "daily book ho ya department us k ander har word
// ka phela character capital rakho", and "jaha jaha import from modisoft
// ha waha srif import likho". A name a person types is written so by the
// server (api/Core/Names.py); these are the names the screen itself
// holds. A button and a sentence stay as sentences are written.

const keys = Object.keys(en) as MessageKey[];

/** A field, a group or a column of the Daily book and of a department. */
const NAMES: MessageKey[] = [
  ...keys.filter((k) => /^(sb\.|exp\.kind\.|exp\.how\.|exp\.col\.|pay\.col\.|coa\.col\.|dept\.col|deptImport\.col|dept\.group\.)/.test(k)),
  "exp.income", "exp.total", "exp.totalIncome", "exp.newName",
  "sbDay.chevron.label", "sbDay.brands.total", "sbDay.brands.difference",
  "sbDay.brands.unknown", "sbDay.brands.gift", "site.line.lotterySales", "site.line.lotteryPaid",
  "sbMonth.totalSales", "sbMonth.totalFuel", "sbDay.reg.title", "coa.result.merchandise",
  "dept.posNo", "dept.minAge", "dept.typePick.label", "dept.taxRate", "dept.nacs",
  "dept.commission.rate", "dept.commission.since", "dept.negative", "dept.negativeShort",
  "dept.taxable", "dept.nonTaxable", "dept.discountable", "dept.ebt", "dept.couponKey",
  "dept.departmentKey", "dept.tillReport", "dept.register", "dept.noRestriction",
  "dept.line.merchandise",
];

/** The one sentence of a popup that says which file it reads, the
 *  refusal of another file, and pages that are about the other program. */
const MAY_NAME_IT: MessageKey[] = [
  "deptImport.lead", "deptImport.leadTip", "pb.importLead", "pb.importLeadTip",
  "srv.noDeptHeader", "srv.noItemHeader", "dev.in.tip", "site.faq.switchAnswer",
];

describe("names on the Daily book and of a department", () => {
  it("every name of the Daily book and a department starts with capitals", () => {
    expect(NAMES.length).toBeGreaterThan(60);
    const small = NAMES.filter((k) => en[k].split(/[\s/(-]+/).some((w) => /^\p{Ll}/u.test(w)));
    expect(small.map((k) => `${k}: ${en[k]}`)).toEqual([]);
  });
});

describe("Import", () => {
  it("no button or title says another program's name", () => {
    const naming = keys.filter((k) => /modisoft/i.test(`${en[k]} ${es[k]}`));
    expect(naming.filter((k) => !MAY_NAME_IT.includes(k))).toEqual([]);
    expect([en["deptImport.open"], en["pb.importOpen"]]).toEqual(["Import", "Import"]);
    // The file it takes is still said, in one line of each popup.
    for (const k of ["deptImport.lead", "pb.importLead"] as const) {
      expect(en[k]).toMatch(/Modisoft/);
      expect(es[k]).toMatch(/Modisoft/);
    }
  });
});
