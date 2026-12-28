import { memo, useId } from "react";

import { stepped, type LineDraft } from "../lib/invoiceLines";
import styles from "./InvoiceQuantity.module.css";
import { t, useT } from "../i18n";

/** How many of an invoice's line: a big minus and plus around the
 *  number. `patch` is the list's own, the same function all the time. */
export const InvoiceQuantity = memo(function InvoiceQuantity({
  line, name, error, patch,
}: {
  line: LineDraft;
  name: string;
  error?: string;
  patch: (key: string, change: (line: LineDraft) => LineDraft) => void;
}) {
  useT(); // re-render on a language switch
  const id = useId();
  return (
    <div
      className={error ? "ds-field ds-field--invalid" : "ds-field"}
    >
      <span className="ds-field__label" aria-hidden="true">{t("invForm.quantity")}</span>
      <div className={styles.step} data-invalid={error ? true : undefined}>
        <button
          type="button" aria-label={t("invForm.oneLess", { name })}
          onClick={() => patch(line.key, (l) => stepped(l, -1))}
        >
          −
        </button>
        <input
          type="text" inputMode="decimal" autoComplete="off" value={line.quantity}
          aria-label={t("invForm.quantityOf", { name })}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? id : undefined}
          onFocus={(e) => e.target.select()}
          onChange={(e) => {
            const typed = e.target.value.replace(/[^\d.]/g, "").replace(/(\..*)\./g, "$1");
            patch(line.key, (l) => ({ ...l, quantity: typed }));
          }}
        />
        <button
          type="button" aria-label={t("invForm.oneMore", { name })}
          onClick={() => patch(line.key, (l) => stepped(l, 1))}
        >
          +
        </button>
      </div>
      {error && <span id={id} className="ds-field__error">{error}</span>}
    </div>
  );
});
