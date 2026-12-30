import { lineName, type LineDraft } from "../lib/invoiceLines";
import { Button, CrossIcon } from "./ui";
import styles from "./InvoiceRemove.module.css";
import { t, useT } from "../i18n";

/** The cross at the end of an invoice's line, while scanning and in the
 *  list: it is gone at once, and a message offers Undo. The next line is
 *  under the pointer then: a double click takes only the one. */
export function RemoveButton({ line, onRemove, className }: {
  line: LineDraft;
  onRemove: (line: LineDraft, byKeyboard: boolean) => void;
  className?: string;
}) {
  useT(); // re-render on a language switch
  return (
    <Button
      tone="ghost" className={[styles.remove, className].filter(Boolean).join(" ")}
      aria-label={t("invForm.removeOf", { name: lineName(line) })}
      onClick={(e) => { if (e.detail < 2) onRemove(line, e.detail === 0); }}
    >
      <CrossIcon size={18} />
      {t("invForm.remove")}
    </Button>
  );
}
