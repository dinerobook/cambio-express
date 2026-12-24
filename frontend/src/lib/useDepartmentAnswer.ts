import { useState } from "react";

import {
  useDepartmentSuggestion, useDepartmentTypes, type Department,
  type DepartmentTypeInfo,
} from "../api/dayclose";
import { useSessionStatus } from "../api/account";
import { useStoreBookAccounts, type StoreBookAccounts } from "../api/storebook";
import { REGISTER_DAY_FLAG } from "../components/navConfig";
import { canDo } from "./access";
import {
  parseRatePercent, ratePercentText, typeName, wayOfDepartment, type MoneyWay,
} from "./departmentTypes";
import { LINE_NEW, LINE_TYPE, MERCHANDISE, NONE, typePlace } from "./storeBookLines";
import { useDebouncedValue } from "./useDebouncedValue";
import { t } from "../i18n";

// What a store says about a department's money (owner, 2026-12-23:
// "usko srif yeh dikhaye k in mein jayega k out mein aur commission ha
// k nahi"): does it come In or go Out, and is a commission kept. All
// the rest follows and is shown, never asked: the type, the Daily book
// line and what the Retail P&L does with it. The department form and
// the Departments page's "3 need you" ask the same way, so the rules
// live here once.
//
// The type comes from the name (`/departments/suggest`); its other
// place is picked on the Chart of accounts page.

/** The type a store-sales department gets while "We keep a commission"
 *  is ticked on it (`COMMISSION_TYPE` in DayClose/Models). */
const COMMISSION_TYPE = "commission_sale";
/** Money handed on, nothing kept: a commission of 0. */
const HANDED_ON_TYPE = "other_money";
/** The person who may say where the sales go. */
const LINE_PERM = "chart_of_accounts.update";
const LINE_NAME_MAX = 40;

/** Where the sales go. */
type BookLineChoice = { line: string; name: string };

/** What the Retail P&L does with the department's money. */
export type OnPl =
  | { kind: "all" | "none" | "lowers" | "expense" | "unchanged" }
  | { kind: "part"; rate: number };

export type DepartmentAnswer = ReturnType<typeof useDepartmentAnswer>;

/** What a save sends of the answer. */
export type AnswerBody = {
  department_type: string;
  is_negative_sales: boolean;
  commission_rate: number;
  book_line?: string;
  book_line_name?: string | null;
};

/** The store's own line already called this, on the same side. */
function lineNamed(
  data: StoreBookAccounts, name: string, out: boolean,
): string | null {
  const wanted = name.trim().toLowerCase();
  return data.lines.find((l) => (
    l.custom && !l.hidden && data.targets.includes(l.key)
    && l.name.trim().toLowerCase() === wanted
    && (l.column === "tenders") === out
  ))?.key ?? null;
}

/** The type when the name could not be looked up. */
function fallbackType(way: MoneyWay, types: DepartmentTypeInfo[]): string {
  const usual = way === "in" ? "merchandise" : "misc";
  return types.some((x) => x.key === usual) ? usual
    : types.find((x) => x.book_side === way)?.key ?? "";
}

/** What kind of money a type's own line holds (the server's
 *  `TYPE_CATEGORY`). */
const TYPE_CATEGORY: Record<DepartmentTypeInfo["revenue_mode"], string> = {
  full_sale: "revenue", commission_only: "liability",
  pass_through: "liability", offset_expense: "expense",
};

function onPl(category: string | null, out: boolean, rate: number): OnPl {
  if (category === "revenue") return { kind: out ? "lowers" : "all" };
  if (category === "expense" || category === "cogs") return { kind: "expense" };
  if (out) return { kind: "unchanged" };
  if (category === null || rate <= 0) return { kind: "none" };
  return rate >= 1 ? { kind: "all" } : { kind: "part", rate };
}

export function useDepartmentAnswer({ name, existing }: {
  /** The department's name as it reads now. */
  name: string;
  existing: Department | null;
}) {
  const kinds = useDepartmentTypes();
  const list = kinds.data;
  const types: DepartmentTypeInfo[] = list?.types ?? [];
  const typed = name.trim();
  const asked = useDebouncedValue(typed);
  const said = useDepartmentSuggestion(asked);
  const looked = typed === "" || (
    typed === asked && !said.isFetching && !said.isPlaceholderData);
  const byWay = typed === "" ? undefined : said.data?.by_way;

  const [picked, setPicked] = useState<MoneyWay | null>(null);
  const [commissionOn, setCommissionOn] = useState<boolean | null>(null);
  const [percent, setPercent] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  const row = (key: string) => types.find((x) => x.key === key);

  // ── In or Out ──
  const saved = existing != null && row(existing.department_type)
    ? existing.department_type : "";
  // Settled already: its own answer, whatever its name reads like now.
  // New, or its name left a doubt: what the name says, if it says it.
  const settledSaved = saved !== "" && existing?.needs !== "kind";
  const nameSays = typed === "" ? "" : said.data?.department_type ?? "";
  const auto = settledSaved ? saved : nameSays;
  const autoWay: MoneyWay | "" = settledSaved
    ? wayOfDepartment(existing!, types) ?? ""
    : nameSays === "" ? "" : row(nameSays)?.book_side === "out" ? "out" : "in";
  const way = picked ?? autoWay;
  const base = way === "" ? "" : way === autoWay ? auto
    : byWay?.[way] ?? (looked && typed !== "" ? fallbackType(way, types) : "");

  // ── The commission ── On everything that comes in but gas, which has
  // its own line and books. Store sales have the box too, off: ticking
  // it moves them to the type whose sales are not the store's own.
  const hasCommission = way === "in" && base !== ""
    && row(base)?.book_line !== "fuel_amount"
    && (Boolean(row(base)?.takes_commission) || row(COMMISSION_TYPE) != null);
  const startRate = base !== "" && base === saved && (
    existing?.commission_rate != null || existing?.answered)
    ? existing?.commission_rate ?? null
    : row(base)?.commission_rate ?? null;
  const keeps = hasCommission && (
    commissionOn ?? (startRate != null || base === COMMISSION_TYPE));
  const percentText = percent ?? (startRate != null ? ratePercentText(startRate) : "");
  const rate = keeps ? parseRatePercent(percentText) : 0;

  // ── The type ──
  let type = base;
  if (keeps) {
    if (rate === 0 && (base === COMMISSION_TYPE || !row(base)?.takes_commission)) {
      type = row(HANDED_ON_TYPE) ? HANDED_ON_TYPE : base;
    } else if (!row(base)?.takes_commission) type = COMMISSION_TYPE;
  } else if (base === COMMISSION_TYPE) {
    type = byWay?.in ?? types.find((x) => x.revenue_mode === "full_sale")?.key ?? base;
  }
  const rules = row(type);
  // A saved one keeps its tick as it was; a new one needs it only on a
  // type that is not on the Out side by itself.
  const negative = existing != null && type === existing.department_type
    && way === autoWay ? existing.is_negative_sales
    : way === "out" && rules?.book_side !== "out";
  const same = existing != null && existing.department_type === type
    && existing.is_negative_sales === negative;

  // ── The Daily book line ── None in a store without the register
  // feed, nor for a person without the Chart of accounts box.
  const feedOn = useSessionStatus().data?.features?.includes(REGISTER_DAY_FLAG) ?? false;
  const chart = useStoreBookAccounts(feedOn && canDo(LINE_PERM));
  const accounts = chart.data;
  /** False while the name on screen, or the store's lines, are still
   *  being looked up: saving then could store what a half-typed name
   *  said, or leave the department on no line. */
  const settled = looked && list != null && !chart.isLoading && !chart.isError;
  /** The kinds or the store's lines did not load: nothing can be
   *  answered until they do. */
  const failed = (kinds.isError && list == null) || chart.isError;
  const out = way === "out";
  const follows = accounts && type !== ""
    ? typePlace(accounts, type, rules?.book_line ?? null, negative) : null;
  let line: BookLineChoice = { line: "", name: "" };
  if (accounts && type !== "") {
    const own = (negative ? t("dept.line.payouts") : typeName(type, types))
      .slice(0, LINE_NAME_MAX);
    const named = lineNamed(accounts, own, out);
    // A place picked on the Chart of accounts page stays.
    if (same && !existing.book_line_from_type) line = { line: existing.book_line, name: "" };
    else if (follows != null) line = { line: LINE_TYPE, name: "" };
    // No line for it yet: the one of that name, else a new one, shown
    // as new and made only when the person saves.
    else if (named) line = { line: named, name: "" };
    else line = { line: LINE_NEW, name: own };
  }
  const savedLine = !same ? null
    : existing.book_line_from_type ? LINE_TYPE : existing.book_line;
  /** The line it lands on: a key, `new`, or "" while unknown. */
  const lands = line.line === LINE_TYPE ? follows ?? NONE : line.line;
  const category = lands === MERCHANDISE ? "revenue" : lands === NONE ? null
    : accounts?.lines.find((l) => l.key === lands)?.category
      ?? (rules ? TYPE_CATEGORY[rules.revenue_mode] : null);

  const errors = {
    way: way === "" ? t("dept.way.needed") : null,
    commission: keeps && (rate == null || Number.isNaN(rate))
      ? t("dept.commission.invalid") : null,
  };

  return {
    types, type, rules, way, settled, accounts, failed,
    retry() {
      if (kinds.isError) void kinds.refetch();
      if (chart.isError) void chart.refetch();
    },
    /** Nothing about where its money goes was changed here. */
    asSaved: same,
    /** The saved type's own rules, to say what a new answer takes off. */
    savedRules: row(saved),
    /** The name said it, nobody picked: worth a word under the cards. */
    guessed: picked == null && way !== "" && !settledSaved,
    unclear: picked == null && way === "" && typed !== "" && settled,
    pick(next: MoneyWay) {
      setPicked(next); setCommissionOn(null); setPercent(null);
    },
    hasCommission, keeps, percentText,
    setKeeps: setCommissionOn, setPercent,
    lands, lineName: line.name,
    /** What the P&L does with it; null = this store's P&L does not read
     *  the register, or nothing is answered yet. */
    onPl: feedOn && type !== "" && !errors.commission
      ? onPl(category, out, rate ?? 0) : null,
    /** Shown only once somebody pressed Save. */
    errors: tried ? errors : { way: null, commission: null },
    /** The answer to send, or null while something is missing (which
     *  then shows beside its box). */
    check(): AnswerBody | null {
      setTried(true);
      if (!settled || type === "" || errors.way || errors.commission) return null;
      const lineAsSaved = savedLine != null ? line.line === savedLine : (
        existing == null && line.line === LINE_TYPE);
      return {
        department_type: type,
        is_negative_sales: negative,
        // 0 = none kept; a type without one ignores it.
        commission_rate: rate ?? 0,
        ...(accounts != null && !lineAsSaved && {
          book_line: line.line,
          book_line_name: line.line === LINE_NEW ? line.name : null,
        }),
      };
    },
  };
}
