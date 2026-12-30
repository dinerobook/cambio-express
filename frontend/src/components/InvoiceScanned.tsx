import { memo, type KeyboardEvent, type Ref } from "react";

import { fmtNumber, fmtQuantity } from "../lib/formatters";
import {
  isCharge, isNew, isStoreUse, lineName, type LineDraft,
} from "../lib/invoiceLines";
import { InvoiceQuantity } from "./InvoiceQuantity";
import { RemoveButton } from "./InvoiceRemove";
import { Button, Input, Pill } from "./ui";
import styles from "./InvoiceScanned.module.css";
import { t, tn, useT } from "../i18n";

// The scan step of a purchase invoice (owner, 2026-12-30): a row for
// every UPC, only the UPC and how many of it, the newest on top. What
// each one is, "Next" asks, for all of them at once; back from there the
// rows have their names. A wrong UPC is put right here, a row too many
// has its cross.

/** The UPC somebody is putting right, in the box of its row. */
export interface UpcEdit {
  key: string;
  text: string;
  /** It is none: said once it was pressed. */
  wrong: boolean;
}

interface Actions {
  patch: (key: string, change: (line: LineDraft) => LineDraft) => void;
  remove: (line: LineDraft, byKeyboard: boolean) => void;
  /** Open the box of a row's UPC, type in it; null = leave it as it was. */
  editUpc: (edit: UpcEdit | null) => void;
  /** It is what the box says now. `on`: the cursor goes on to the next
   *  scan. */
  setUpc: (on: boolean) => void;
}

export function InvoiceScanned({ lines, edit, hot, actions, onEnter, ref }: {
  lines: LineDraft[];
  edit: UpcEdit | null;
  /** The line the last scan went on. */
  hot: { key: string; n: number } | null;
  actions: Actions;
  onEnter: (e: KeyboardEvent<HTMLLIElement>) => void;
  ref?: Ref<HTMLOListElement>;
}) {
  return (
    <ol ref={ref} className={styles.list}>
      {lines.map((line) => (
        <Row
          key={line.key} line={line} edit={edit?.key === line.key ? edit : null}
          actions={actions} onEnter={onEnter}
          flash={hot?.key === line.key ? hot.n % 2 : null}
        />
      ))}
    </ol>
  );
}

/** How much was scanned, to hold against the paper's own count. */
export function InvoiceCount({ lines }: { lines: LineDraft[] }) {
  // The bags came in a box too, and the paper counts them.
  const goods = lines.filter((l) => !isCharge(l) || l.storeUse);
  const many = (back: boolean) => goods.filter((l) => l.sentBack === back)
    .reduce((sum, l) => sum + (Number(l.quantity) || 0), 0);
  const came = many(false);
  const back = many(true);
  return (
    <p className={styles.count} role="status">
      {goods.length === 0 ? t("invForm.nothingScanned") : (
        <>
          <strong>{tn("invForm.nItems", goods.length, fmtNumber)}</strong>
          {came > 0 && <span>{t("invForm.nInAll", { quantity: fmtQuantity(came) })}</span>}
          {back > 0 && <span>{t("invForm.nBack", { quantity: fmtQuantity(back) })}</span>}
        </>
      )}
    </p>
  );
}

const Row = memo(function Row({ line, edit, flash, actions, onEnter }: {
  line: LineDraft;
  edit: UpcEdit | null;
  flash: number | null;
  actions: Actions;
  onEnter: (e: KeyboardEvent<HTMLLIElement>) => void;
}) {
  useT(); // re-render on a language switch
  const name = lineName(line);
  return (
    <li
      className={styles.row} onKeyDown={onEnter} data-line={line.key}
      data-flash={flash ?? undefined}
    >
      <span className={styles.who}>
        {line.name && <strong>{line.name}</strong>}
        {edit ? <UpcBox line={line} edit={edit} actions={actions} /> : line.code && (
          <span className={styles.upc}>
            <span className={styles.code}>{line.code}</span>
            <Button
              tone="ghost" className={styles.edit} data-edit-upc
              aria-label={t("invForm.editUpcOf", { name })}
              onClick={() => actions.editUpc({
                key: line.key, text: line.code, wrong: false,
              })}
            >
              {t("invForm.editUpc")}
            </Button>
          </span>
        )}
        {isStoreUse(line) && <Pill tone="info">{t("invForm.storeUse")}</Pill>}
        {isNew(line) && <Pill tone="warning">{t("invForm.newItem")}</Pill>}
        {line.sentBack && <Pill tone="warning">{t("bought.sentBack")}</Pill>}
      </span>
      <InvoiceQuantity line={line} name={name} patch={actions.patch} />
      <RemoveButton line={line} onRemove={actions.remove} />
    </li>
  );
});

/** The UPC in a box, marked, so the right one is scanned or typed over
 *  it. A scan is this row's while it is open, wherever the cursor is
 *  (InvoiceLines). */
function UpcBox({ line, edit, actions }: {
  line: LineDraft;
  edit: UpcEdit;
  actions: Actions;
}) {
  const wrong = `${line.key}-wrong`;
  return (
    <span className={styles.upcBox}>
      <span className={styles.upc}>
        <Input
          type="text" value={edit.text} maxLength={80} autoFocus
          className={styles.code} autoComplete="off" autoCorrect="off" spellCheck={false}
          aria-label={t("invForm.upcOf", { name: lineName(line) })}
          aria-invalid={edit.wrong || undefined}
          aria-describedby={edit.wrong ? wrong : undefined}
          onFocus={(e) => e.target.select()}
          onChange={(e) => actions.editUpc({
            key: line.key, text: e.target.value, wrong: false,
          })}
          onBlur={() => actions.setUpc(false)}
          onKeyDown={(e) => {
            if (e.key !== "Enter" && e.key !== "Escape") return;
            e.preventDefault();
            e.stopPropagation(); // the row's Enter goes to its next box
            if (e.key === "Enter") return actions.setUpc(true);
            const row = e.currentTarget.closest("li");
            actions.editUpc(null);
            setTimeout(() => {
              row?.querySelector<HTMLElement>("[data-edit-upc]")?.focus();
            });
          }}
        />
        <Button
          tone="secondary"
          // The box keeps the cursor till the click: left, it is gone.
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => actions.setUpc(true)}
        >
          {t("invForm.done")}
        </Button>
      </span>
      {edit.wrong && (
        <span id={wrong} role="alert" className="ds-field__error">
          {t("item.scanBad")}
        </span>
      )}
    </span>
  );
}
