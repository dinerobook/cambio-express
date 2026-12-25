import { useState } from "react";

import {
  useDepartmentSuggestion, useDepartmentTypes, type Department,
} from "../api/dayclose";
import { isIsoDay, todayIso } from "./datetime";
import { LOTTERY, SERVICE, parseRatePercent, ratePercentText } from "./departmentTypes";
import { useDebouncedValue } from "./useDebouncedValue";
import { t } from "../i18n";

// What a department is (owner, 2026-12-23): one of five types, whether
// it is a negative department (its money goes out), and for Lottery and
// Service the commission the store keeps. The name fills all three in;
// the person decides, and is told by name when the type looks wrong
// ("Money Order Fee" under Misc). Whether it shows on the Daily book,
// In or Out, is never asked here: that is the Chart of accounts'. The
// department form and the Departments page's "3 need you" ask the same
// way, so the rules live here once.

export type DepartmentAnswer = ReturnType<typeof useDepartmentAnswer>;

/** What a save sends of the answer. */
type AnswerBody = {
  type_group: string;
  is_negative_sales: boolean;
  /** Only where the box shows; 1 = all of it is the store's (a fee). */
  commission_rate?: number;
  /** The first day a changed percent counts; left out = today. */
  commission_since?: string;
};

export function useDepartmentAnswer({ name, existing }: {
  /** The department's name as it reads now. */
  name: string;
  existing: Department | null;
}) {
  const kinds = useDepartmentTypes();
  const list = kinds.data;
  const typed = name.trim();
  const asked = useDebouncedValue(typed);
  const query = useDepartmentSuggestion(asked);
  const looked = typed === "" || (
    typed === asked && !query.isFetching && !query.isPlaceholderData);
  const said = typed === "" ? undefined : query.data;

  const [picked, setPicked] = useState<string | null>(null);
  const [negativePicked, setNegative] = useState<boolean | null>(null);
  const [percent, setPercent] = useState<string | null>(null);
  const [since, setSince] = useState(() => todayIso());
  const [tried, setTried] = useState(false);

  // ── The type ── Settled already: its own answer, whatever its name
  // reads like now. New, or its name left a doubt: what the name says.
  // A name that says nothing of itself (KEY COPY, WINNERS) is no reason
  // to start from another type than the saved one.
  const saved = existing?.type_group ?? "";
  const settledSaved = saved !== "" && (
    existing?.needs !== "kind" || (said?.type_group != null && !said.sure));
  const group = picked ?? (settledSaved ? saved : said?.type_group ?? "");
  const asSaved = existing != null && group === saved && saved !== "";
  const byName = group !== "" && said?.type_group === group;

  // ── A negative department ── A saved tick stays with its type; where
  // the type is still asked, a name that says money out sets it too.
  const saysOut = byName && said.is_negative_sales;
  const negative = negativePicked ?? (
    asSaved ? existing.is_negative_sales || (!settledSaved && saysOut) : saysOut);

  // ── The commission ── On what is sold for others. Nothing is kept of
  // money paid out.
  const hasCommission = (group === LOTTERY || group === SERVICE) && !negative;
  const usual = list?.types.find(
    (x) => x.group_key === group && x.commission_rate != null,
  )?.commission_rate ?? null;
  const sameKind = asSaved && !existing.is_negative_sales;
  const startRate = !hasCommission ? null
    : sameKind && (existing.commission_rate != null || existing.answered)
      ? existing.commission_rate ?? 0
      // Nobody said yet: what the name says, else the type's, else an
      // empty box, never a 0 a person could save unread.
      : byName ? said.commission_rate ?? 0
        : usual;
  const percentText = percent ?? (startRate != null ? ratePercentText(startRate) : "");
  const rate = hasCommission ? parseRatePercent(percentText) : null;
  // A percent changed on one that was answered: the days before keep
  // the old one, so an old month never moves.
  // Not one that was all the store's: its days are sales already, and
  // its new percent starts today on a line of its own.
  const wasAllIncome = list?.types.find(
    (x) => x.key === existing?.department_type)?.revenue_mode === "full_sale";
  const dated = hasCommission && sameKind && existing.answered && !wasAllIncome
    && rate != null && !Number.isNaN(rate) && rate !== (existing.commission_rate ?? 0);

  const errors = {
    type: group === "" ? t("dept.typePick.needed") : null,
    commission: hasCommission && (rate == null || Number.isNaN(rate))
      ? t("dept.commission.invalid") : null,
    since: dated && (!isIsoDay(since) || since > todayIso())
      ? t("dept.commission.sinceInvalid") : null,
  };

  return {
    groups: list?.groups ?? [], group, negative,
    /** The rule rows of the type, for what the form may offer. */
    rules: (list?.types ?? []).filter((x) => x.group_key === group),
    /** False while the name on screen is still being looked up: saving
     *  then could store what a half-typed name said. */
    settled: looked && list != null,
    failed: kinds.isError && list == null,
    retry() { void kinds.refetch(); },
    /** The type and the tick are as they were saved. */
    asSaved: asSaved && negative === existing.is_negative_sales,
    /** The name said it, nobody picked: worth a word under the box. */
    guessed: picked == null && group !== "" && !settledSaved,
    unclear: picked == null && group === "" && typed !== "" && looked && list != null,
    /** The name says another type than the one chosen. */
    looksLike: looked && group !== "" && said?.type_group && said.type_group !== group
      && (said.sure || existing == null)
      ? said.type_group : null,
    /** The name reads like money paid out, and the tick is off. */
    looksNegative: looked && byName && said.is_negative_sales && !negative,
    /** A tick a person set stays theirs, whatever the type. */
    pick(next: string) { setPicked(next); setPercent(null); },
    setNegative,
    hasCommission, percentText, setPercent, dated, since, setSince,
    /** Shown only once somebody pressed Save. */
    errors: tried ? errors : { type: null, commission: null, since: null },
    /** The answer to send, or null while something is missing (which
     *  then shows beside its box). */
    check(): AnswerBody | null {
      setTried(true);
      if (list == null || !looked) return null;
      if (errors.type || errors.commission || errors.since) return null;
      return {
        type_group: group,
        is_negative_sales: negative,
        ...(hasCommission && { commission_rate: rate ?? 0 }),
        ...(dated && since !== todayIso() && { commission_since: since }),
      };
    },
  };
}
