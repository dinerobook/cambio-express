import {
  useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState,
  type KeyboardEvent, type Ref,
} from "react";
import { flushSync } from "react-dom";

import { useDepartments } from "../api/dayclose";
import { lookupScanCodes, type ScanLookup } from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import { fmtNumber, fmtQuantity } from "../lib/formatters";
import {
  addRow, addScan, asCameIn, asItWas, asStoreUse, askedAs, chargeLine, costsOfOne, couldBeUpc,
  isCharge, isNew, isUsed, isWaiting, lineName, lookedUp, MOST_LINES, newItemGap,
  newItemLines, onOneRow, patchNewItem, putBack, recoded, withPrice, type LineDraft,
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
import { InvoiceScanned, type UpcEdit } from "./InvoiceScanned";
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
// The same lines are seen two ways: the scan step, where a UPC is a row at
// once and nobody is asked what it is (InvoiceScanned.tsx), and the list
// with everything about each (InvoiceLine.tsx). "Next" goes from the one
// to the other and looks up all that was scanned, in one go.

/** What the last scan did, in the list or while only scanning. */
interface Said { line: LineDraft; table: boolean }

/** Only scanning, or everything about each line; "wait" = the page asks
 *  for something else first, and hears a scan all the same. */
export type LinesView = "wait" | "scan" | "table";

export interface LinesHandle {
  /** Asks what everything scanned is, before the list opens; the reason
   *  when it could not, null = all of it is known. */
  lookUp: () => Promise<string | null>;
}

/** While only scanning: how many of it. In the list also of what. */
function SaidOf({ line, table }: Said) {
  const many = Number(line.quantity) || 0;
  const fresh = table && isNew(line);
  return (
    <>
      {fresh ? <Pill tone="warning">{t("invForm.newItem")}</Pill>
        : <span className={styles.tick} aria-hidden="true">✓</span>}
      <span>
        {tNodes(!table ? line.sentBack ? "invForm.saidRowBack" : "invForm.saidRow"
          : fresh ? "invForm.saidNew"
            : line.sentBack ? "invForm.saidBack" : "invForm.saidIn", {
          name: <strong>{line.name || line.code}</strong>,
          quantity: !table ? fmtQuantity(many)
            : tn(line.unit === "case" ? "invForm.nCases" : "invForm.nPieces",
              many, fmtQuantity),
        })}
      </span>
    </>
  );
}

export function InvoiceLines({
  view, onMany, vendorId, inStock, lines, setLines, checked, finishing, onFinishing,
  onWaiting, onScan, onAdded, ref,
}: {
  view: LinesView;
  /** From the table to only scanning; left out where "Back" does it. */
  onMany?: () => void;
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
  ref?: Ref<LinesHandle>;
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
  // `still`: the person is somewhere else already, the page stays there.
  const [hot, setHot] = useState<{ key: string; n: number; still: boolean } | null>(null);
  // The view a scan finds that began in another one.
  const seen = useRef(view);
  const undos = useRef<(() => void)[]>([]);

  // The lines as they are when a lookup comes back, not when it left.
  const now = useRef(lines);
  useEffect(() => { now.current = lines; }, [lines]);
  const put = useCallback((next: LineDraft[]) => {
    now.current = next;
    setLines(next);
  }, [setLines]);

  /** It is seen where it went, and said beside the scan box. */
  const show = useCallback((line: LineDraft, still = false) => {
    setSaid({ line, table: seen.current === "table" });
    setHot((cur) => ({ key: line.key, n: (cur?.n ?? 0) + 1, still }));
  }, []);

  // ── Only scanning ──
  const onRow = useCallback((code: string, by: "scan" | "hand") => {
    const next = addRow(now.current, code, sentBack, by);
    put(next);
    show(next[0]);
    onAdded();
  }, [put, show, sentBack, onAdded]);

  // The UPC somebody is putting right.
  const [edit, setEdit] = useState<UpcEdit | null>(null);
  const editing = useRef(edit);
  const editUpc = useCallback((next: UpcEdit | null) => {
    editing.current = next;
    setEdit(next);
  }, []);
  /** That row's UPC is this one now; false = it is none, and its box
   *  says so. `left`: the cursor went somewhere else. */
  const setUpc = useCallback((code: string, by: "scan" | "hand", left = false) => {
    const { current: box } = editing;
    if (box == null) return true;
    if (!couldBeUpc(code)) {
      editUpc({ ...box, text: code, wrong: true });
      return false;
    }
    editUpc(null);
    const before = now.current;
    const next = recoded(before, box.key, code, by);
    if (next !== before) {
      put(next);
      // Its own row, or the one it went into.
      const back = before.find((l) => l.key === box.key)?.sentBack;
      const line = next.find((l) => l.key === box.key)
        ?? next.find((l) => l.code === code && l.sentBack === back);
      if (line) show(line, left);
    }
    return true;
  }, [editUpc, put, show]);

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
    put(next);
    show(next[0]);
    onAdded();
  }, [put, show, onAdded, inStock]);

  // ── "Next" ──
  useImperativeHandle(ref, () => ({
    async lookUp() {
      const answers = new Map<string, ScanLookup>();
      // A box left open is what it says now.
      if (!setUpc(editing.current?.text.trim() ?? "", "hand")) return t("item.scanBad");
      // Again for what was scanned, or put right, while it was asked.
      for (;;) {
        const waiting = now.current.filter(isWaiting);
        const none = waiting.find((l) => answers.get(askedAs(l))?.kind === "invalid");
        if (none) return `${none.code}: ${t("item.scanBad")}`;
        const asked = [...new Map(waiting.map((l) => [askedAs(l), l]))].slice(0, MOST_LINES);
        if (asked.length === 0) return null;
        try {
          const found = await lookupScanCodes(asked.map(([, l]) => ({
            code: l.code, by_hand: l.lookUp === "hand",
          })), vendorId);
          asked.forEach(([as], i) => answers.set(as, found[i]));
        } catch (err) {
          return `${apiErrorMessage(err, t("item.findFailed"))} ${t("invForm.nothingLost")}`;
        }
        const known = new Map([...answers].filter(([, one]) => one.kind !== "invalid"));
        put(lookedUp(now.current, known, inStock));
        starts.current.forEach((start) => {
          start.lines = lookedUp(start.lines, known, inStock);
        });
      }
    },
  }), [setUpc, put, vendorId, inStock]);

  const nameOf = useCallback((code: string) => (
    now.current.find((l) => isNew(l) && l.code === code)?.name.trim() ?? ""), []);
  const isOn = useCallback((itemId: number) => (
    now.current.some((l) => l.itemId === itemId)), []);

  // On to the next step, the cursor is where the next scan goes.
  useEffect(() => {
    if (seen.current !== view && view !== "wait") scan.current?.focus();
    // A row nobody looked up yet does not come back into the list.
    if (view === "table") undos.current.splice(0).forEach((close) => close());
    // Nor is a UPC put right where nobody sees its box.
    if (view !== "scan" && editing.current) editUpc(null);
    seen.current = view;
  }, [view, editUpc]);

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
    if (was) put(asItWas(now.current, was));
    if (!onScan(code)) return false;
    // With the box of a UPC open it is that row's, wherever the cursor is.
    if (editing.current == null || seen.current !== "scan") return true;
    if (setUpc(code, "scan")) scan.current?.focus();
    return false;
  }, [put, onScan, setUpc]);

  // Never under the bar at the bottom: seen without a hand on the mouse.
  useEffect(() => {
    if (hot == null || hot.still) return;
    [...list.current?.children ?? []]
      .find((row) => (row as HTMLElement).dataset.line === hot.key)
      ?.scrollIntoView?.({ block: "nearest" });
  }, [hot]);

  // "Undo" is about this page: it goes when the page does.
  useEffect(() => () => undos.current.forEach((close) => close()), []);
  const undo = useCallback((gone: LineDraft[], message: string) => {
    const before = now.current;
    const at = before.indexOf(gone[0]);
    undos.current.push(toast({
      message, tone: "info", duration: 9000,
      action: {
        label: t("bell.undo"),
        onClick: () => {
          const back = putBack(now.current, before, gone, at);
          put(seen.current === "scan" ? onOneRow(back, gone, before) : back);
        },
      },
    }));
  }, [put, toast]);
  // The lines as they were when the cursor last came into a box.
  const inBox = useRef<LineDraft[] | undefined>(undefined);
  const actions: LineActions = useMemo(() => ({
    patch: (key, change) =>
      put(now.current.map((l) => (l.key === key ? change(l) : l))),
    price: (line, price) => put(withPrice(now.current, line, price, inBox.current)),
    cameIn: (line) => put(asCameIn(now.current, line)),
    department: (line, departmentId) =>
      put(patchNewItem(now.current, line.code, { departmentId })),
    remove: (line, byKeyboard) => {
      if (isUsed(line)) {
        undo([line], t("invForm.removed", { name: lineName(line) }));
      }
      if (editing.current?.key === line.key) editUpc(null);
      // It is not on the invoice any more: nothing says it is.
      setSaid((cur) => (cur?.line.key === line.key ? null : cur));
      put(now.current.filter((l) => l.key !== line.key));
      // The button is gone; on a phone the keyboard stays down.
      if (byKeyboard) scan.current?.focus();
    },
    finish: onFinishing,
  }), [put, undo, editUpc, onFinishing]);
  const rowActions = useMemo(() => ({
    patch: actions.patch, remove: actions.remove, editUpc,
    setUpc: (on: boolean) => {
      const ok = setUpc(editing.current?.text.trim() ?? "", "hand", !on);
      if (ok && on) scan.current?.focus();
    },
  }), [actions, editUpc, setUpc]);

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
  // The one in the popup, and the one after it, down the list.
  const at = fresh.findIndex((l) => l.code === finishing);
  const inPopup = at < 0 ? null : fresh[at];
  const left = toFinish.filter((l) => l.code !== finishing);
  const nextUp = left.find((l) => fresh.indexOf(l) > at) ?? left[0];
  const finished = useRef<string | undefined>(undefined);
  useEffect(() => { if (inPopup) finished.current = inPopup.key; }, [inPopup]);
  /** Its line's button, else the name of what is no item now. */
  function afterPopup() {
    const line = [...list.current?.querySelectorAll<HTMLElement>("[data-line]") ?? []]
      .find((el) => el.dataset.line === finished.current);
    return line?.querySelector<HTMLElement>("[data-finish], input")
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
        onRow={table ? undefined : onRow} onFound={onFound} onWaiting={onWaiting}
        onScanStart={onScanStart} onScan={taken} nameOf={nameOf} isOn={isOn}
        onNoItem={addNoItem} onMany={onMany}
        newestBox={() => list.current?.querySelector("input") ?? null}
        said={said?.table === table ? <SaidOf {...said} /> : t("invForm.scanHelp")}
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
            <div className={styles.forAll}>
              <DepartmentPicker
                label={t("invForm.departmentForAll")} value={null}
                onPick={departmentForAll}
              />
            </div>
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
          ref={list} lines={shown} edit={edit} hot={hot} actions={rowActions}
          onEnter={onEnter}
        />
      ) : (
        <div className={styles.lines}>
          <ol
            ref={list} className={styles.list}
            onFocus={() => { inBox.current = now.current; }}
          >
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
