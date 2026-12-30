import type { ReactNode, Ref } from "react";

import type { PriceBookItem } from "../api/catalog";
import type { FindNotice, NewItemStart } from "../lib/findItem";
import { popupIsOpen, useScanner } from "../lib/useScanner";
import { FindItem } from "./FindItem";
import { Alert, Button } from "./ui";
import styles from "./ScanBox.module.css";
import { t, useT } from "../i18n";

/** The big box a page starts at (the item page, a category or price
 *  group, Count stock): `FindItem` with its button and what the page puts
 *  after it on the same row. A scan goes here wherever the cursor is, so
 *  it never lands in a price or saves a half-typed page. */
export function ScanBox({
  value, onChange, onPick, onCode, onNew, onScanStart, button, busy, ref,
  children,
}: {
  value: string;
  onChange: (next: string) => void;
  onPick: (item: PriceBookItem) => void;
  /** `byHand`: typed, not scanned. */
  onCode: (code: string, byHand: boolean) => void;
  onNew?: (start: NewItemStart) => void;
  /** Keys may be the start of a scan: what puts the page back as it is
   *  now, for a figure kept finer than its box shows it. */
  onScanStart?: () => () => void;
  button: string;
  busy?: boolean;
  /** The row; its first input is the box. */
  ref?: Ref<HTMLDivElement>;
  children?: ReactNode;
}) {
  useScanner((code, putBack) => {
    putBack?.();
    if (popupIsOpen()) return;
    onChange("");
    onCode(code, false);
  }, onScanStart);
  return (
    <div ref={ref} className={styles.row}>
      <FindItem
        big scans value={value} onChange={onChange} onPick={onPick}
        onCode={(code) => onCode(code, true)} onNew={onNew} button={button} busy={busy}
      />
      {children}
    </div>
  );
}

/** What the last find said, under the box: a UPC the store does not have
 *  is added from here. */
export function ScanNotice({ notice, onNew }: {
  notice: FindNotice;
  onNew: (start: NewItemStart) => void;
}) {
  useT(); // re-render on a language switch
  const { tone, text, start } = notice;
  return (
    <div className={styles.notice}>
      <Alert tone={tone}>
        {text}
        {start && (
          <div className="ds-alert-actions">
            <Button size="sm" tone="secondary" onClick={() => onNew(start)}>
              {t("itemList.addNew")}
            </Button>
          </div>
        )}
      </Alert>
    </div>
  );
}
