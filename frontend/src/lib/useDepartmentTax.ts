import { useState } from "react";

import type { Department } from "../api/dayclose";
import { MERCHANDISE_GROUP, parseRatePercent, ratePercentText } from "./departmentTypes";
import type { DepartmentAnswer } from "./useDepartmentAnswer";
import { t } from "../i18n";

// The tax boxes Merchandise opens (owner, 2026-12-23): Taxable / Non
// taxable and the sales tax percent. The department form and the
// Departments page's "3 need you" ask the same way.

export type DepartmentTax = ReturnType<typeof useDepartmentTax>;

export function useDepartmentTax(answer: DepartmentAnswer, existing: Department | null) {
  // Only Merchandise asks about tax. One of another type that is taxed
  // already keeps it, and its box, until its type changes.
  const allowed = answer.group === MERCHANDISE_GROUP || Boolean(
    existing?.is_taxable && answer.group === existing.type_group
    && answer.rules.some((x) => x.allow_tax),
  );
  // Most of what a store sells is taxed. One whose saved type is never
  // taxed was never asked about it.
  const [picked, setTaxable] = useState<boolean | null>(null);
  const taxable = picked ?? (
    existing != null && answer.group === existing.type_group
      ? existing.is_taxable : true);
  // How much; empty = not said.
  const [rateText, setRateText] = useState(
    existing?.tax_rate != null ? ratePercentText(existing.tax_rate) : "",
  );
  const [rateError, setRateError] = useState<string | null>(null);

  function checkRate(): number | null {
    const rate = parseRatePercent(rateText);
    const wrong = rate != null && Number.isNaN(rate);
    setRateError(wrong ? t("dept.taxRateInvalid") : null);
    return rate;
  }

  return {
    allowed, taxable, setTaxable, rateText, rateError, checkRate,
    setRateText(text: string) { setRateText(text); setRateError(null); },
    /** The new answer would take the tax off a saved department. */
    loses: existing != null && answer.group !== "" && !allowed && existing.is_taxable,
    /** What to send, or null while the percent is not one. */
    check(): { is_taxable: boolean; tax_rate: number | null } | null {
      if (!allowed || !taxable) return { is_taxable: false, tax_rate: null };
      const rate = checkRate();
      return rate != null && Number.isNaN(rate) ? null : { is_taxable: true, tax_rate: rate };
    },
  };
}
