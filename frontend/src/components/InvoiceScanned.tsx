import { memo, type KeyboardEvent, type Ref } from "react";

import { fmtNumber, fmtQuantity } from "../lib/formatters";
import {
  isCharge, isNew, isStoreUse, type BuyUnit, type LineDraft,
} from "../lib/invoiceLines";
import { FinishButton } from "./InvoiceNewItem";
import { InvoiceQuantity } from "./InvoiceQuantity";
import { Button, Pill } from "./ui";
import styles from "./InvoiceScanned.module.css";
import { t, tn, useT } from "../i18n";

// The scan step of a purchase invoice: what was scanned so far and how
// many of each, the newest on top. No cost and no other box: a person
// with a scanner in the hand looks for the name and the number only, and
// a long invoice stays quick. The rest is asked in the list after it. A
// number nobody sells here yet has its button here too: some want to say
// what it is while they hold it.

interface Actions {
  patch: (key: string, change: (line: LineDraft) => LineDraft) => void;
  remove: (line: LineDraft, byKeyboard: boolean) => void;
  finish: (code: string) => void;
}

export function InvoiceScanned({ lines, open, hot, actions, onEnter, ref }: {
  lines: LineDraft[];
  /** The codes of new items nobody said enough about yet. */
  open: Set<string>;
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
          key={line.key} line={line} open={isNew(line) && open.has(line.code)}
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
  const amounts = (back: boolean) => (["case", "each"] as BuyUnit[]).map((unit) => {
    const many = goods.filter((l) => l.unit === unit && l.sentBack === back)
      .reduce((sum, l) => sum + (Number(l.quantity) || 0), 0);
    return many > 0 && tn(
      unit === "case" ? "invForm.nCases" : "invForm.nPieces", many, fmtQuantity,
    );
  }).filter(Boolean).join(", ");
  const back = amounts(true);
  return (
    <p className={styles.count} role="status">
      {goods.length === 0 ? t("invForm.nothingScanned") : (
        <>
          <strong>{tn("invForm.nItems", goods.length, fmtNumber)}</strong>
          {amounts(false) && <span>{amounts(false)}</span>}
          {back && <span>{t("invForm.nBack", { quantity: back })}</span>}
        </>
      )}
    </p>
  );
}

const Row = memo(function Row({ line, open, flash, actions, onEnter }: {
  line: LineDraft;
  open: boolean;
  flash: number | null;
  actions: Actions;
  onEnter: (e: KeyboardEvent<HTMLLIElement>) => void;
}) {
  useT(); // re-render on a language switch
  const name = line.name || line.code;
  return (
    <li
      className={styles.row} onKeyDown={onEnter} data-line={line.key}
      data-new={isNew(line) || undefined} data-flash={flash ?? undefined}
    >
      <span className={styles.who}>
        {line.name && <strong>{line.name}</strong>}
        {line.code && <span className={styles.code}>{line.code}</span>}
        {isStoreUse(line) && <Pill tone="info">{t("invForm.storeUse")}</Pill>}
        {isNew(line) && <Pill tone="warning">{t("invForm.newItem")}</Pill>}
        {line.sentBack && <Pill tone="warning">{t("bought.sentBack")}</Pill>}
        {isNew(line) && <FinishButton line={line} open={open} onFinish={actions.finish} />}
      </span>
      <InvoiceQuantity line={line} name={name} patch={actions.patch} />
      <span className="ds-muted">
        {t(line.unit === "case" ? "invForm.case" : "invForm.each")}
      </span>
      <Button
        tone="ghost" aria-label={t("invForm.removeOf", { name })}
        onClick={(e) => actions.remove(line, e.detail === 0)}
      >
        {t("invForm.remove")}
      </Button>
    </li>
  );
});
