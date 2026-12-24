import { useState } from "react";

import {
  useDepartmentSuggestion, useDepartmentTypes, type Department,
  type DepartmentTypeGroup, type DepartmentTypeInfo,
} from "../api/dayclose";
import { useSessionStatus } from "../api/account";
import { useStoreBookAccounts, type StoreBookAccounts } from "../api/storebook";
import { REGISTER_DAY_FLAG } from "../components/navConfig";
import { canDo } from "./access";
import {
  groupOfType, parseRatePercent, ratePercentText, typeName,
} from "./departmentTypes";
import { LINE_NEW, LINE_TYPE, typePlace } from "./storeBookLines";
import { useDebouncedValue } from "./useDebouncedValue";
import { t } from "../i18n";

// The one question on a department, "What is this department?" (owner,
// 2026-12-23), and all that follows from its answer: the type, whether
// the money comes in or goes out, the Daily book line and the
// commission. The department form and the Departments page's "3 need
// you" ask it the same way, so the rules live here once.
//
// The answers are the superadmin's type groups; the type inside one is
// what the department's name says (`/departments/suggest`).

/** The type a store-sales department gets while "We keep a commission"
 *  is ticked on it (`COMMISSION_TYPE` in DayClose/Models). */
const COMMISSION_TYPE = "commission_sale";
/** The person who may say where the sales go. */
const LINE_PERM = "chart_of_accounts.update";
const LINE_NAME_MAX = 40;

/** Where the sales go; "" = nothing picked. */
export type BookLineChoice = { line: string; name: string };

export type DepartmentAnswer = ReturnType<typeof useDepartmentAnswer>;

/** What a save sends of the answer. */
export type AnswerBody = {
  department_type: string;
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

export function useDepartmentAnswer({ name, existing, negative = false }: {
  /** The department's name as it reads now. */
  name: string;
  existing: Department | null;
  /** "Negative sales" ticked under More settings. */
  negative?: boolean;
}) {
  const kinds = useDepartmentTypes();
  const list = kinds.data;
  const types: DepartmentTypeInfo[] = list?.types ?? [];
  const groups: DepartmentTypeGroup[] = (list?.groups ?? []).filter(
    (g) => types.some((x) => x.group_key === g.key),
  );
  const typed = name.trim();
  const asked = useDebouncedValue(typed);
  const said = useDepartmentSuggestion(asked);
  const looked = typed === "" || (
    typed === asked && !said.isFetching && !said.isPlaceholderData);
  const byGroup = said.data?.by_group;

  const [picked, setPicked] = useState<string | null>(null);
  const [commissionOn, setCommissionOn] = useState<boolean | null>(null);
  const [percent, setPercent] = useState<string | null>(null);
  const [linePicked, setLinePicked] = useState<BookLineChoice | null>(null);
  const [tried, setTried] = useState(false);

  // ── The type ──
  const saved = existing != null && types.some((x) => x.key === existing.department_type)
    ? existing.department_type : "";
  const savedGroup = groupOfType(saved, types, groups)?.key ?? "";
  // Settled already: its own answer, whatever its name reads like now.
  // New, or its name left a doubt: what the name says, if it says it.
  const auto = saved && existing?.needs !== "kind"
    ? saved : (typed === "" ? "" : said.data?.department_type ?? "");
  const base = picked == null ? auto
    : picked === savedGroup ? saved
      : byGroup?.[picked] ?? types.find((x) => x.group_key === picked)?.key ?? "";
  const row = (key: string) => types.find((x) => x.key === key);
  const saleType = row(COMMISSION_TYPE);
  // Store sales have the box too, off: ticking it moves them to the
  // type whose sales are not the store's own.
  const maySwitch = saleType != null && base !== ""
    && row(base)?.group_key === saleType.group_key;

  // ── The commission ──
  const startRate = base !== "" && base === saved && (
    existing?.commission_rate != null || existing?.answered)
    ? existing?.commission_rate ?? null
    : row(base)?.commission_rate ?? null;
  const hasCommission = Boolean(row(base)?.takes_commission) || maySwitch;
  const keeps = hasCommission && (commissionOn ?? startRate != null);
  const percentText = percent ?? (startRate != null ? ratePercentText(startRate) : "");
  const plain = base === COMMISSION_TYPE
    ? types.find((x) => (
      x.group_key === saleType?.group_key && x.key !== COMMISSION_TYPE))?.key ?? base
    : base;
  // "Negative sales" (a coupon, a bottle refund): the type of the same
  // answer that may pay money out, when the plain one may not.
  const payoutType = row(plain)?.allow_negative_sales ? plain
    : types.find((x) => (
      x.group_key === row(plain)?.group_key && x.allow_negative_sales))?.key;
  const mayPayOut = payoutType != null && !keeps;
  // A type of the superadmin's own that takes a commission keeps it itself.
  const type = maySwitch && keeps
    && (base === COMMISSION_TYPE || !row(base)?.takes_commission) ? COMMISSION_TYPE
    : negative && mayPayOut ? payoutType : plain;
  const rules = row(type);
  const group = groupOfType(type, types, groups);

  // ── The Daily book line ── Asked of nobody in a store without the
  // register feed, nor of a person without the Chart of accounts box.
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
  const takesOut = Boolean(rules?.allow_negative_sales) && negative;
  const out = takesOut || rules?.book_side === "out";
  const follows = accounts && type !== ""
    ? typePlace(accounts, type, rules?.book_line ?? null, takesOut) : null;
  const sameType = existing != null && existing.department_type === type;
  let line: BookLineChoice = { line: "", name: "" };
  if (linePicked) line = linePicked;
  else if (accounts && type !== "") {
    const own = (takesOut && rules?.book_side !== "out"
      ? t("dept.line.payouts") : typeName(type, types)).slice(0, LINE_NAME_MAX);
    const named = lineNamed(accounts, own, out);
    if (sameType && !existing.book_line_from_type) line = { line: existing.book_line, name: "" };
    else if (follows != null) line = { line: LINE_TYPE, name: "" };
    // No line for it yet: the one of that name, else a new one, shown
    // as new and made only when the person saves.
    else if (named) line = { line: named, name: "" };
    else line = { line: LINE_NEW, name: own };
  }
  const savedLine = !sameType ? null
    : existing.book_line_from_type ? LINE_TYPE : existing.book_line;

  const rate = keeps ? parseRatePercent(percentText) : 0;
  const errors = {
    kind: type === "" ? t("dept.kind.needed") : null,
    // Ticked with 0 would take the sales off the store's and keep
    // nothing of them.
    commission: keeps && !rate ? t("dept.commission.invalid") : null,
    line: line.line === LINE_NEW && !line.name.trim() ? t("dept.line.needName") : null,
  };

  return {
    types, groups, type, rules, group, settled, accounts, failed,
    retry() {
      if (kinds.isError) void kinds.refetch();
      if (chart.isError) void chart.refetch();
    },
    /** Nothing about where its money goes was changed here. */
    asSaved: sameType && (accounts == null || line.line === savedLine)
      && negative === existing.is_negative_sales,
    /** The saved type's own rules, to say what a new answer takes off. */
    savedRules: row(saved),
    /** The name said it, nobody picked: worth a word under the cards. */
    guessed: picked == null && type !== "" && (existing == null || existing.needs === "kind"),
    unclear: picked == null && type === "" && typed !== "" && settled,
    pick(key: string) {
      setPicked(key); setCommissionOn(null); setPercent(null); setLinePicked(null);
    },
    hasCommission, keeps, percentText,
    /** "Negative sales" may be ticked on it. */
    mayPayOut,
    setKeeps(next: boolean) { setCommissionOn(next); setLinePicked(null); },
    setPercent,
    line, follows, setLine: setLinePicked, takesOut: out,
    /** Shown only once somebody pressed Save. */
    errors: tried ? errors : { kind: null, commission: null, line: null },
    /** The answer to send, or null while something is missing (which
     *  then shows beside its box). */
    check(): AnswerBody | null {
      setTried(true);
      if (!settled || errors.kind || errors.commission || errors.line) return null;
      const lineAsSaved = savedLine != null ? line.line === savedLine : (
        existing == null && line.line === LINE_TYPE);
      return {
        department_type: type,
        // 0 = none kept; a type without one ignores it.
        commission_rate: rate ?? 0,
        ...(accounts != null && !lineAsSaved && {
          book_line: line.line,
          book_line_name: line.line === LINE_NEW ? line.name.trim() : null,
        }),
      };
    },
  };
}
