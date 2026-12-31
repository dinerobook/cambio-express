import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { invoiceSums, isCharge, isUsed, type LineDraft } from "../lib/invoiceLines";
import { KpiCard, KpiGrid } from "./ui";
import styles from "./InvoiceSums.module.css";
import { t, tn, useT } from "../i18n";

/** The foot of a purchase invoice: what its items cost, what they sell
 *  for, and the margin of all of it (`invoiceSums`). */
export function InvoiceSums({ lines }: { lines: LineDraft[] }) {
  useT(); // re-render on a language switch
  const sums = invoiceSums(lines);
  if (sums == null) return null;
  const { cost, retail, margin, left } = sums;
  const loses = margin != null && margin < 0;
  const notes = [
    lines.some((l) => isCharge(l) && isUsed(l)) && t("invForm.sumsItemsOnly"),
    left > 0 && tn("invForm.sumsLeft", left, fmtNumber),
  ].filter(Boolean);
  return (
    <div className={styles.sums} role="group" aria-label={t("invForm.sums")}>
      <KpiGrid minWidth="11rem">
        <KpiCard label={t("invForm.total")} value={fmtMoney2(cost)} />
        <KpiCard label={t("invForm.totalRetail")} value={fmtMoney2(retail)} />
        <KpiCard
          label={t("invForm.marginOfAll")} tone={loses ? "negative" : "neon"}
          colorValue={loses} value={margin == null ? "—" : `${margin.toFixed(1)}%`}
        />
      </KpiGrid>
      {notes.length > 0 && <p className={styles.note}>{notes.join(" ")}</p>}
    </div>
  );
}
