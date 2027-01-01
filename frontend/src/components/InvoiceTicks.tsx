import type { ReactNode } from "react";

import { formatDate } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import { Checkbox } from "./ui";
import styles from "./InvoiceTicks.module.css";
import { t, useT } from "../i18n";

export interface TickInvoice {
  id: number;
  invoice_number: string;
  invoice_date: string;
  total: number;
}

/** A vendor's invoices to tick, each with its date and what it comes
 *  to: "Pay Coca-Cola" and the bank row that paid them. */
export function InvoiceTicks<Row extends TickInvoice>({ rows, isTicked, onTick, note }: {
  rows: Row[];
  isTicked: (inv: Row) => boolean;
  onTick: (inv: Row, on: boolean) => void;
  /** More of it, after the date: "Not paid yet". */
  note?: (inv: Row) => ReactNode;
}) {
  useT(); // re-render on a language switch
  return (
    <div className={styles.invoices}>
      {rows.map((inv) => (
        <div key={inv.id} className={styles.invoice}>
          <Checkbox checked={isTicked(inv)} onChange={(on) => onTick(inv, on)}>
            <strong>{inv.invoice_number}</strong>{" "}
            <span className="ds-muted">
              {formatDate(inv.invoice_date)}
              {inv.total < 0 && ` · ${t("bought.sentBack")}`}
              {note && <>{" · "}{note(inv)}</>}
            </span>
          </Checkbox>
          <span className="ds-mono">{fmtMoney2(inv.total)}</span>
        </div>
      ))}
    </div>
  );
}
