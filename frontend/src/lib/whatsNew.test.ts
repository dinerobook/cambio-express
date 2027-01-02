import { describe, expect, it } from "vitest";

import { en } from "../i18n/en";
import { es } from "../i18n/es";
import { findAccess } from "./access";
import type { IdentityClaims } from "./auth";
import { entriesFor, isNew, linkOf, NEWEST, WHATS_NEW } from "./whatsNew";

const ALL = ["module_money_services", "module_price_book", "check_desk"];

function person(over: Partial<IdentityClaims> = {}): IdentityClaims {
  return {
    user_id: 7, username: "ana", role: "employee", store_id: 1, permissions: [], ...over,
  } as IdentityClaims;
}
const names = (es_: readonly { title: string }[]) => es_.map((e) => e.title);

describe("the entries", () => {
  it("are newest first, each with its own number", () => {
    for (let i = 1; i < WHATS_NEW.length; i += 1) {
      expect(WHATS_NEW[i].n).toBeLessThan(WHATS_NEW[i - 1].n);
      expect(WHATS_NEW[i].date <= WHATS_NEW[i - 1].date).toBe(true);
    }
    expect(NEWEST).toBe(Math.max(...WHATS_NEW.map((e) => e.n)));
    expect(WHATS_NEW.length).toBeLessThanOrEqual(20);
  });

  it("have a real day, a page that exists, and short words in both languages", () => {
    for (const e of WHATS_NEW) {
      expect(new Date(`${e.date}T00:00:00Z`).toISOString().slice(0, 10)).toBe(e.date);
      if (e.to) expect(findAccess(e.to), e.to).toBeTruthy();
      expect(en[e.title].length).toBeLessThanOrEqual(70);
      for (const words of [en[e.body], es[e.body]]) expect(words.length).toBeLessThanOrEqual(240);
      expect(es[e.title]).not.toBe(en[e.title]);
    }
  });

  it("leave no words behind when an old one is deleted", () => {
    const own = ["title", "new", "unread", "none", "open", "openNamed"];
    const used = new Set(WHATS_NEW.flatMap((e) => [e.title, e.body] as string[]));
    const left = Object.keys(en).filter((k) => k.startsWith("whatsNew.")
      && !used.has(k) && !own.includes(k.slice("whatsNew.".length)));
    expect(left).toEqual([]);
  });
});

describe("who reads what", () => {
  it("a person without the box or the module is not told", () => {
    const list = names(entriesFor({ identity: person(), features: ALL }));
    expect(list).toEqual(["whatsNew.filters"]);
    const buyer = person({ permissions: ["purchases.read"] });
    expect(names(entriesFor({ identity: buyer, features: ALL }))).toContain("whatsNew.purchases");
    expect(names(entriesFor({ identity: buyer, features: [] }))).not.toContain("whatsNew.purchases");
  });

  it("a page open to more people than the change is for asks its own box", () => {
    const reads = person({ permissions: ["check_cashing_checks.read"] });
    const fixes = person({ permissions: ["check_cashing_checks.read", "check_cashing_checks.update"] });
    expect(names(entriesFor({ identity: reads, features: ALL }))).not.toContain("whatsNew.fixCheck");
    expect(names(entriesFor({ identity: fixes, features: ALL }))).toContain("whatsNew.fixCheck");
  });

  it("the Check Desk app tells check cashing's only", () => {
    const list = entriesFor({
      identity: person({ permissions: ["dashboard.read", "check_cashing.read"] }),
      features: ALL, deskApp: true,
    });
    expect(names(list)).toEqual(["whatsNew.cashCheck"]);
  });

  it("nobody, or modules not known yet: nothing", () => {
    expect(entriesFor({ identity: null, features: ALL })).toEqual([]);
    expect(entriesFor({ identity: person(), features: undefined })).toEqual([]);
  });

  it("the superadmin reads all of them, without links to a store's pages", () => {
    const sa = person({ role: "superadmin", store_id: null });
    expect(entriesFor({ identity: sa, features: ALL })).toHaveLength(WHATS_NEW.length);
    expect(linkOf(WHATS_NEW.find((e) => e.to === "/batches")!, sa)).toBeUndefined();
    expect(linkOf(WHATS_NEW.find((e) => e.to === "/batches")!, person())).toBe("/batches");
  });
});

it("new = not read, and not from before the login was made", () => {
  const e = { ...WHATS_NEW[0], n: 5, date: "2027-01-02" };
  const who = { whats_new_seen: 4, created_at: "2026-10-08T10:00:00" };
  expect(isNew(e, who)).toBe(true);
  expect(isNew(e, { ...who, whats_new_seen: 5 })).toBe(false);
  expect(isNew(e, { ...who, created_at: "2027-01-03T10:00:00" })).toBe(false);
  expect(isNew(e, { ...who, created_at: "2027-01-02T23:00:00" })).toBe(true);
  expect(isNew(e, { ...who, created_at: "" })).toBe(true);
});
