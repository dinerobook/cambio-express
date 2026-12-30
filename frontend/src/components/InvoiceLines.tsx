import {
  useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent,
} from "react";
import { flushSync } from "react-dom";

import { useDepartments } from "../api/dayclose";
import type { ScanLookup } from "../api/catalog";
import { fmtNumber, fmtQuantity } from "../lib/formatters";
import {
  addScan, asCameIn, asStoreUse, chargeLine, costsOfOne, isCharge, isNew, isUsed, lineName,
  newItemGap, newItemLines, patchNewItem, withGroupPrice, withPrice, type LineDraft,
  type NewItemPart,
} from "../lib/invoiceLines";
import { hasPermission } from "../lib/permissions";
import { DepartmentPicker } from "./DepartmentPicker";
import {
  InvoiceLine, type Checked, type LineActions,
} from "./InvoiceLine";
import { InvoiceFinishItem } from "./InvoiceNewItem";
import {
  InvoiceScan, type ScanHandle, type ScanStart, type Waiting,
} from "./InvoiceScan";
import { InvoiceScanned } from "./InvoiceScanned";
import { InvoiceSums } from "./InvoiceSums";
import {
  Button, EmptyState, ErrorState, Pill, Section, useToast,
} from "./ui";
import styles from "./InvoiceLines.module.css";
import { t, tn, tNodes, useT } from "../i18n";

// The items of a purchase invoice (routes/PurchaseInvoiceForm.tsx).
// Scan an item and its line appears right under the box, already filled
// the way it was bought the last time; the same item again counts one
// more. A code nobody sells here yet is a line at once too, marked
// "New item": the button on it asks what it is, when there is time. By
// the case or by the piece, the line says what ONE comes to.
//
// The same lines are seen two ways: a light list with only how many, to
// scan the whole paper in one go, and the list with everything about
// each (InvoiceLine.tsx).

/** What the last scan did. */
interface Said { name: string; quantity: string; back: boolean; fresh: boolean }

/** Only scanning, or everything about each line; "wait" = the page asks
 *  for something else first, and hears a scan all the same. */
export type LinesView = "wait" | "scan" | "table";

const amount = (line: LineDraft) => (line.unit === "case"
  ? tn("invForm.nCases", Number(line.quantity) || 0, fmtQuantity)
  : tn("invForm.nPieces", Number(line.quantity) || 0, fmtQuantity));

export function InvoiceLines({
  view, onMany, vendorId, inStock, lines, setLines, checked, finishing, onFinishing,
  onWaiting, onScan, onAdded,
}: {
  view: LinesView;
  /** From the table to only scanning. */
  onMany: () => void;
  /** Whose invoice it is; null = not said yet. */
  vendorId: number | null;
  /** The items a Verify of it put in the stock already. */
  inStock: ReadonlySet<number | null>;
  lines: LineDraft[];
  setLines: (next: LineDraft[]) => void;
  checked: Checked;
  /** The new item whose popup is open, by its code. */
  finishing: string | null;
  onFinishing: (code: string | null) => void;
  /** Something scanned is not on the invoice yet. */
  onWaiting: (waiting: Waiting) => void;
  /** The scanner was used; false = the page takes nothing now. */
  onScan: (code: string) => boolean;
  /** An item went on the invoice. */
  onAdded: () => void;
}) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const loaded = useDepartments();
  const departments = useMemo(() => loaded.data?.departments ?? [], [loaded.data]);
  const scan = useRef<ScanHandle>(null);
  const list = useRef<HTMLOListElement>(null);
  const [sentBack, setSentBack] = useState(false);
  const [said, setSaid] = useState<Said | null>(null);
  // The line the last scan went on: `n` tells two scans of it apart.
  const [hot, setHot] = useState<{ key: string; n: number } | null>(null);

  // The lines as they are when a lookup comes back, not when it left.
  const now = useRef(lines);
  useEffect(() => { now.current = lines; }, [lines]);
  const put = useCallback((next: LineDraft[]) => {
    now.current = next;
    setLines(next);
  }, [setLines]);

  // The lists as they were when the last few scans began.
  const starts = useRef<ScanStart[]>([]);
  const onFound = useCallback((
    found: ScanLookup, back: boolean, times: number, typed: NewItemPart | null = null,
  ) => {
    // Named by hand, a line that was scanned gets its name, not one more.
    const nameless = typed != null && now.current.some((l) => (
      isNew(l) && l.code === found.code && l.sentBack === back));
    const more = nameless ? 0 : times;
    const added = addScan(now.current, found, back, more, inStock);
    // It came while the next one is being scanned: that one's box is put
    // back to a list that has this one.
    starts.current.forEach((start) => {
      start.lines = addScan(start.lines, found, back, more, inStock);
    });
    const next = typed ? patchNewItem(added, found.code, {
      name: typed.name,
      // Left open, it is what the register sold it as, if it did.
      ...(typed.departmentId != null && { departmentId: typed.departmentId }),
      ...(typed.price > 0 && { price: typed.price }),
    }) : added;
    const [line] = next;
    put(next);
    setSaid({
      name: line.name || line.code, quantity: amount(line), back,
      fresh: isNew(line),
    });
    setHot((cur) => ({ key: line.key, n: (cur?.n ?? 0) + 1 }));
    onAdded();
  }, [put, onAdded, inStock]);

  const nameOf = useCallback((code: string) => (
    now.current.find((l) => isNew(l) && l.code === code)?.name.trim() ?? ""), []);
  const isOn = useCallback((itemId: number) => (
    now.current.some((l) => l.itemId === itemId)), []);

  // On to the next step, the cursor is where the next scan goes.
  const seen = useRef(view);
  useEffect(() => {
    if (seen.current !== view && view !== "wait") scan.current?.focus();
    seen.current = view;
  }, [view]);

  // A scan while the cursor is in a box of a line leaves the line as it
  // was: also its cost, which is kept finer than the box shows it.
  const onScanStart = useCallback(() => {
    const start = { lines: now.current };
    // On a slow computer one scan is as many starts as it has digits.
    starts.current = [...starts.current.slice(-15), start];
    return start;
  }, []);
  const taken = useCallback((code: string, before: ScanStart | undefined) => {
    const at = document.activeElement?.closest<HTMLElement>("[data-line]")?.dataset.line;
    const was = before?.lines.find((l) => l.key === at);
    if (before && was) {
      // The price in its box was of its whole price group.
      const priced = new Map(before.lines.map((l) => [l.key, l.price]));
      const back = now.current.map((l) => {
        const price = priced.get(l.key) ?? l.price;
        return l.key === at ? was : l.price === price ? l : { ...l, price };
      });
      // A new item came in and went back: it is one item on both lines.
      put(isNew(was) ? patchNewItem(back, was.code, {
        name: was.name, departmentId: was.departmentId, price: was.price,
      }) : back);
    }
    return onScan(code);
  }, [put, onScan]);

  // Never under the bar at the bottom: seen without a hand on the mouse.
  useEffect(() => {
    if (hot == null) return;
    list.current?.firstElementChild?.scrollIntoView?.({ block: "nearest" });
  }, [hot]);

  /** Each as it was: in its place if it is still there, else where the
   *  first of them stood. */
  const putBack = useCallback((before: LineDraft[], gone: LineDraft[], at: number) => {
    // Another price was typed for its price group meanwhile: that one.
    const moved = now.current.some((l) => (
      !gone.some((g) => g.key === l.key)
      && before.find((b) => b.key === l.key)?.price !== l.price));
    const its = moved ? gone.map((g) => withGroupPrice(g, now.current)) : gone;
    const lost = its.filter((g) => !now.current.some((l) => l.key === g.key));
    const rest = now.current.map((l) => its.find((g) => g.key === l.key) ?? l);
    put([...rest.slice(0, at), ...lost, ...rest.slice(at)]);
  }, [put]);
  // "Undo" is about this page: it goes when the page does.
  const undos = useRef<(() => void)[]>([]);
  useEffect(() => () => undos.current.forEach((close) => close()), []);
  const undo = useCallback((gone: LineDraft[], message: string) => {
    const before = now.current;
    const at = before.indexOf(gone[0]);
    undos.current.push(toast({
      message, tone: "info", duration: 9000,
      action: { label: t("bell.undo"), onClick: () => putBack(before, gone, at) },
    }));
  }, [putBack, toast]);
  const actions: LineActions = useMemo(() => ({
    patch: (key, change) =>
      put(now.current.map((l) => (l.key === key ? change(l) : l))),
    price: (line, price) => put(withPrice(now.current, line, price)),
    cameIn: (line) => put(asCameIn(now.current, line)),
    department: (line, departmentId) =>
      put(patchNewItem(now.current, line.code, { departmentId })),
    remove: (line, byKeyboard) => {
      if (isUsed(line)) {
        undo([line], t("invForm.removed", { name: lineName(line) }));
      }
      put(now.current.filter((l) => l.key !== line.key));
      // The button is gone; on a phone the keyboard stays down.
      if (byKeyboard) scan.current?.focus();
    },
    finish: onFinishing,
  }), [put, undo, onFinishing]);

  /** A line that is no item goes last, its name box first. */
  function addNoItem(storeUse: boolean) {
    put([...now.current, chargeLine(sentBack, storeUse)]);
    setTimeout(() => {
      list.current?.querySelector<HTMLInputElement>("li:last-child input")?.focus();
    });
  }

  /** Enter goes on to the next box and from a line's last one to the
   *  scan box; it never saves a half-typed invoice. */
  const onEnter = useCallback((e: KeyboardEvent<HTMLLIElement>) => {
    if (e.key !== "Enter" || !(e.target instanceof HTMLInputElement)) return;
    e.preventDefault();
    // (The margin waits for a cost: nobody can be in its box yet.)
    const boxes = [...e.currentTarget.querySelectorAll<HTMLInputElement | HTMLSelectElement>(
      "input, select",
    )].filter((one) => !one.disabled);
    const next = boxes[boxes.indexOf(e.target) + 1];
    if (next == null) scan.current?.focus();
    else {
      // Marked once the box shows its plain number ("20.40" is "20.4"
      // there): a browser lets go of the mark when the text changes.
      flushSync(() => next.focus());
      if (next instanceof HTMLInputElement) next.select();
    }
  }, []);

  // ── New items to finish ──
  const fresh = newItemLines(lines);
  const gapOf = (l: LineDraft) => newItemGap(l, departments);
  const toFinish = fresh.filter((l) => gapOf(l) != null);
  const noDepartment = fresh.filter(
    (l) => !departments.some((d) => d.id === l.departmentId),
  );
  const open = new Set(toFinish.map((l) => l.code));
  // The one in the popup, and the one after it, down the list.
  const at = fresh.findIndex((l) => l.code === finishing);
  const inPopup = at < 0 ? null : fresh[at];
  const left = toFinish.filter((l) => l.code !== finishing);
  const nextUp = left.find((l) => fresh.indexOf(l) > at) ?? left[0];
  const finished = useRef<string | undefined>(undefined);
  useEffect(() => { if (inPopup) finished.current = inPopup.key; }, [inPopup]);
  /** Its line's button, else the name of what is no item now; while one
   *  only scans, the box for the next scan. */
  function afterPopup() {
    const line = [...list.current?.querySelectorAll<HTMLElement>("[data-line]") ?? []]
      .find((el) => el.dataset.line === finished.current);
    return line?.querySelector<HTMLElement>(table ? "[data-finish], input" : "[data-finish]")
      ?? scan.current?.input() ?? null;
  }

  function forStoreUse(line: LineDraft) {
    // It came in and went back: both lines of it are no item.
    const its = now.current.filter((l) => isNew(l) && l.code === line.code);
    undo(its, t("invForm.storeUseDone", { name: line.name || line.code }));
    put(now.current.map((l) => (its.includes(l) ? asStoreUse(l) : l)));
    // Nothing of it is left to finish later.
    setSaid(null);
    onFinishing(null);
  }

  function departmentForAll(id: number) {
    const codes = new Set(noDepartment.map((l) => l.code));
    put(now.current.map((l) => (
      isNew(l) && codes.has(l.code) ? { ...l, departmentId: id } : l
    )));
  }

  const table = view === "table";
  // Another price for an item is the price book's: its Edit box.
  const mayPrice = hasPermission("catalog", "update");
  // A delivery fee comes in no box: it waits in the list.
  const shown = table ? lines : lines.filter((l) => !isCharge(l) || l.storeUse);
  const used = lines.filter(isUsed).length;
  const costs = costsOfOne(lines);
  return (
    <Section
      title={!table ? t("invForm.scanAll")
        : used > 0 ? t("invForm.itemsCount", { count: fmtNumber(used) })
          : t("invForm.items")}
    >
      <InvoiceScan
        ref={scan} vendorId={vendorId} sentBack={sentBack} onSentBack={setSentBack}
        onFound={onFound} onWaiting={onWaiting}
        onScanStart={onScanStart} onScan={taken} nameOf={nameOf} isOn={isOn}
        onNoItem={table ? addNoItem : undefined} onMany={table ? onMany : undefined}
        newestBox={() => list.current?.querySelector("input") ?? null}
        said={said == null ? t("invForm.scanHelp") : (
          <>
            {said.fresh
              ? <Pill tone="warning">{t("invForm.newItem")}</Pill>
              : <span className={styles.tick} aria-hidden="true">✓</span>}
            <span>
              {tNodes(said.fresh ? "invForm.saidNew"
                : said.back ? "invForm.saidBack" : "invForm.saidIn", {
                name: <strong>{said.name}</strong>, quantity: said.quantity,
              })}
            </span>
          </>
        )}
      />
      {table && loaded.isError && fresh.length > 0 && (
        <ErrorState
          message={t("invForm.departmentsFailed")}
          onRetry={() => { void loaded.refetch(); }}
        />
      )}
      {table && toFinish.length > 0 && (
        <div className={styles.finish}>
          <strong>{tn("invForm.toFinish", toFinish.length, fmtNumber)}</strong>
          {noDepartment.length > 1 && departments.length > 0 && (
            <DepartmentPicker
              label={t("invForm.departmentForAll")} value={null}
              onPick={departmentForAll}
            />
          )}
          <Button className={styles.start} onClick={() => onFinishing(toFinish[0].code)}>
            {t(toFinish.length > 1 ? "invForm.finishThem" : "invForm.finishIt")}
          </Button>
        </div>
      )}
      {shown.length === 0 ? (
        <EmptyState title={t(table ? "invForm.emptyTitle" : "invForm.scanFirst")} body={t(
          !table ? "invForm.scanAllBody"
            : hasPermission("catalog", "read") ? "invForm.emptyBody" : "invForm.emptyBodyCode",
        )} />
      ) : !table ? (
        <InvoiceScanned
          ref={list} lines={shown} open={open} hot={hot} actions={actions}
          onEnter={onEnter}
        />
      ) : (
        <div className={styles.lines}>
          <ol ref={list} className={styles.list}>
            {shown.map((line) => (
              <InvoiceLine
                key={line.key} line={line} one={costs.get(line.key) ?? null}
                gap={gapOf(line)}
                checked={checked} actions={actions} mayPrice={mayPrice}
                flash={hot?.key === line.key ? hot.n % 2 : null}
                onEnter={onEnter}
              />
            ))}
          </ol>
          <InvoiceSums lines={lines} />
        </div>
      )}
      <InvoiceFinishItem
        line={inPopup} one={(inPopup && costs.get(inPopup.key)) ?? null}
        left={left.length}
        onChange={(change) => {
          if (inPopup) put(patchNewItem(now.current, inPopup.code, change));
        }}
        onNext={() => onFinishing(nextUp.code)}
        onStoreUse={() => { if (inPopup) forStoreUse(inPopup); }}
        onClose={() => onFinishing(null)}
        focusAfter={afterPopup}
      />
    </Section>
  );
}
