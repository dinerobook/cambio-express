import type { RefObject } from "react";

import { fmtMoney2 } from "../lib/formatters";
import { explainGap, isUsed, type LineDraft } from "../lib/invoiceLines";
import { gapSentence, gapWords } from "../lib/invoiceWords";
import { cents } from "../lib/itemPrice";
import { MoneyInput } from "./ui";
import styles from "./InvoiceBar.module.css";
import { t, useT } from "../i18n";

// What a purchase invoice comes to beside the total printed on the
// paper, always in sight at the bottom of the page: the one check that
// says every line was typed right.

export function InvoiceBar({
  lines, adds, paper, typed, paperBox, onPaper, onTurn,
}: {
  lines: LineDraft[];
  /** The lines and the tax. */
  adds: number;
  /** The paper's total as money owed; null = not typed yet. */
  paper: number | null;
  /** The figure as it stands in the box. */
  typed: number | null;
  /** Holds that box, for the page to put the cursor in. */
  paperBox: RefObject<HTMLDivElement | null>;
  onPaper: (paper: number | null) => void;
  /** Puts a line on the other side: sent back, or received. */
  onTurn: (line: LineDraft) => void;
}) {
  useT(); // re-render on a language switch
  const gap = paper == null ? 0 : cents(paper - adds);
  const why = gap === 0 ? null : explainGap(lines.filter(isUsed), gap);
  const none = !lines.some(isUsed);
  const fits = paper != null && gap === 0 && !none;
  return (
    <div className={styles.bar}>
      <div>
        <span className={styles.label}>{t("invForm.addsUpTo")}</span>
        <strong className={styles.amount}>{fmtMoney2(adds)}</strong>
      </div>
      <div ref={paperBox}>
        <MoneyInput
          label={t("invForm.paperTotal")} value={typed ?? 0} placeholder="0.00"
          zeroTyped={typed === 0} allowNegative fullWidth
          onZeroTyped={(zero) => onPaper(zero ? 0 : null)}
          onChange={(n) => { if (n !== 0) onPaper(n); }}
        />
      </div>
      <div
        className={styles.say} role="status"
        data-state={paper == null || none ? undefined : fits ? "fits" : "off"}
      >
        <strong>
          {none ? t("invForm.noItems")
            : paper == null ? t("invForm.typePaper")
              : fits ? <><span aria-hidden="true">✓ </span>{t("invForm.matches")}</>
                : gapWords(paper, adds)}
        </strong>
        {why != null && !none && (
          <span>
            {gapSentence(why)}
            {why.kind !== "is" && (
              <>
                {" "}
                <button type="button" onClick={() => onTurn(why.line)}>
                  {t("invForm.changeIt")}
                </button>
              </>
            )}
          </span>
        )}
      </div>
    </div>
  );
}
