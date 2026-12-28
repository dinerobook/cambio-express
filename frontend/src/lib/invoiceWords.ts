import { fmtMoney2 } from "./formatters";
import type { GapReason, LineDraft } from "./invoiceLines";
import { cents } from "./itemPrice";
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

/** "$20.00 is missing" / "$20.00 too much". `paper`: what it says is
 *  owed. On a credit memo (minus) what is missing makes the lines too
 *  high: goods sent back that nobody scanned yet. */
export function gapWords(paper: number, adds: number): string {
  const gap = cents(paper < 0 && adds <= 0 ? adds - paper : paper - adds);
  return gap > 0
    ? t("invForm.missing", { amount: fmtMoney2(gap) })
    : t("invForm.tooMuchBy", { amount: fmtMoney2(-gap) });
}
