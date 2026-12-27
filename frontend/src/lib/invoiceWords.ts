import { fmtMoney2 } from "./formatters";
import type { GapReason, LineDraft } from "./invoiceLines";
import { t } from "../i18n";

// The difference between an invoice's lines and its paper, in words.

const nameOf = (line: LineDraft) => line.name || line.code;

/** What the difference probably is, in a sentence. */
export function gapSentence(why: GapReason | null): string {
  if (why == null) return "";
  if (why.kind !== "is") {
    return t(why.kind === "wentBack" ? "invForm.gapWentBack" : "invForm.gapCameIn", {
      name: nameOf(why.line),
    });
  }
  const names = why.lines.map(({ line, one }) => (!one ? nameOf(line)
    : t(line.unit === "case" ? "invForm.oneCaseOf" : "invForm.oneOf", { name: nameOf(line) })));
  return names.length === 1
    ? t("invForm.gapIs", { name: names[0] })
    : t("invForm.gapIsOr", { name: names[0], other: names[1] });
}

/** "$20.00 is missing" / "$20.00 too much". */
export function gapWords(gap: number): string {
  return gap > 0
    ? t("invForm.missing", { amount: fmtMoney2(gap) })
    : t("invForm.tooMuchBy", { amount: fmtMoney2(-gap) });
}
