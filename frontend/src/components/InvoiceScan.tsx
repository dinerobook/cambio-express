import {
  useCallback, useEffect, useImperativeHandle, useRef, useState, type Ref,
} from "react";

import {
  lookupScanCode, type PriceBookItem, type ScanLookup,
} from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import { isName } from "../lib/findItem";
import {
  NO_ITEM, couldBeUpc, type LineDraft, type NewItemDraft, type NewItemPart,
} from "../lib/invoiceLines";
import { useDebouncedValue } from "../lib/useDebouncedValue";
import { useInTurn } from "../lib/useInTurn";
import { popupIsOpen, useScanner } from "../lib/useScanner";
import { FindItem } from "./FindItem";
import { ReceivedIcon, SentBackIcon } from "./InvoiceIcons";
import { InvoiceNewItem } from "./InvoiceNewItem";
import { Alert, Button, SegmentedControl } from "./ui";
import styles from "./InvoiceScan.module.css";
import { useT } from "../i18n";

// The one box everything goes through on a purchase invoice (FindItem.tsx):
// a scanner types the UPC and presses Enter, a person may type it, or the
// item's name, and pick it from the list. What the box does not find goes
// in with the buttons under it: a new item, a charge, a thing for the
// store's own use.
// While one only scans, a UPC is a row at once and nobody is asked what it
// is (owner, 2026-12-30): "Next" asks for all of them. In the list it is
// looked up as it comes; what could not be waits here, so nothing scanned
// is lost.

/** A scan that could not be looked up. It stays until it is dealt with:
 *  the next good scan must not hide it. */
interface Missed {
  code: string;
  sentBack: boolean;
  byHand: boolean;
  text: string;
  /** It may work the next time (no connection). */
  again: boolean;
  /** How often it was scanned: that many were bought. */
  times: number;
}

export interface ScanHandle { focus: () => void; input: () => HTMLInputElement | null }

/** The invoice's lines as a scan begins. */
export interface ScanStart { lines: LineDraft[] }

/** What keeps the invoice from being saved: a scan still being looked
 *  up, or something in the box that is not on it. */
export type Waiting = "" | "looking" | "box";

const isTyping = (el: EventTarget | null) =>
  el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement;

export function InvoiceScan({
  vendorId, sentBack, onSentBack, onRow, onFound, onWaiting, onScanStart, onScan,
  onNoItem, onMany, isOn, nameOf, newestBox, said, ref,
}: {
  /** Whose invoice it is; null = not said yet. */
  vendorId: number | null;
  /** Which way the next scan goes. */
  sentBack: boolean;
  onSentBack: (back: boolean) => void;
  /** While one only scans: the UPC as it came, not looked up. Then the
   *  buttons for what the box does not find wait for the list. */
  onRow?: (code: string, by: "scan" | "hand") => void;
  /** `typed`: a new item put in by hand. */
  onFound: (
    found: ScanLookup, sentBack: boolean, times: number, typed?: NewItemPart | null,
  ) => void;
  /** Something scanned is not on the invoice yet: it must not be saved
   *  without it. */
  onWaiting: (waiting: Waiting) => void;
  /** Keys may be the start of a scan: the lines as they are now. */
  onScanStart: () => ScanStart;
  /** The scanner was used, wherever the cursor is; false = not now. */
  onScan: (code: string, before: ScanStart | undefined) => boolean;
  /** A charge, or a thing for the store's own use. */
  onNoItem: (storeUse: boolean) => void;
  onMany?: () => void;
  /** The invoice has this item already. */
  isOn: (itemId: number) => boolean;
  /** What a new item on the invoice is called; "" = none has the code. */
  nameOf: (code: string) => string;
  /** The first box of the line that came on last. */
  newestBox: () => HTMLElement | null;
  /** What the last scan did. */
  said: React.ReactNode;
  ref?: Ref<ScanHandle>;
}) {
  const t = useT();
  const inTurn = useInTurn();
  const box = useRef<HTMLDivElement>(null);
  const [code, setCode] = useState("");
  const [missed, setMissed] = useState<Missed[]>([]);
  const [fresh, setFresh] = useState<NewItemDraft | null>(null);
  // Its number is being looked up: the next scan is the next item.
  const [adding, setAdding] = useState(false);
  // Where the cursor goes when that popup closes.
  const after = useRef<"" | "line" | "box">("");
  const [asking, setAsking] = useState(0);
  // What a code was the last time: a case scanned ten times is asked for
  // once, so the other nine wait for nobody.
  const known = useRef(new Map<string, ScanLookup>());
  const text = code.trim();
  const waiting = text !== "" || missed.length > 0 ? "box" : asking > 0 ? "looking" : "";
  // Said only when it takes a while: most answers are there at once.
  const slow = useDebouncedValue(asking > 0, 400) && asking > 0;
  useEffect(() => onWaiting(waiting), [onWaiting, waiting]);

  const input = () => box.current?.querySelector<HTMLInputElement>("[data-scan-box]") ?? null;
  const focus = useCallback(() => input()?.focus(), []);
  useImperativeHandle(ref, () => ({ focus, input }), [focus]);

  // Digits typed while the cursor is on a button (+ of a line, Remove)
  // are meant for here: they would do nothing there.
  useEffect(() => {
    function onKey(e: globalThis.KeyboardEvent) {
      if (!/^\d$/.test(e.key) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (isTyping(e.target) || popupIsOpen()) return;
      if (e.target instanceof HTMLSelectElement
        && [...e.target.options].some((o) => o.text.trim().startsWith(e.key))) return;
      focus();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [focus]);

  // ── From the list ──
  function pick(item: PriceBookItem) {
    setCode("");
    focus();
    // In its turn: a scan still on its way goes on first.
    void inTurn(async () => onFound({
      code: item.pos_code, kind: "custom", note: "", item, product: null,
      register_item: null,
    }, sentBack, 1));
  }

  // ── By hand ──
  const openFresh = (start: Partial<NewItemDraft>) => setFresh({ ...NO_ITEM, ...start });

  function addFresh(found: ScanLookup, typed: NewItemPart | null) {
    // Typed by hand, how many and the cost are too: on to its first box.
    after.current = typed ? "line" : "box";
    setFresh(null);
    setCode("");
    onFound(found, sentBack, 1, typed);
  }

  // ── By its code ──
  const drop = (gone: Missed) => setMissed((cur) => cur.filter((m) => m !== gone));

  /** The box empties at once, so the next one can be scanned while the
   *  last is on its way; they go on one after another. */
  function look(wanted: string, back: boolean, times: number, byHand: boolean) {
    setAsking((n) => n + 1);
    void inTurn(async () => {
      try {
        // A number typed by hand may be the vendor's own for an item.
        const key = `${byHand ? vendorId : "scan"} ${wanted}`;
        const had = known.current.get(key);
        const found = had?.item && isOn(had.item.id)
          ? had : await lookupScanCode(wanted, byHand, vendorId);
        known.current.set(key, found);
        if (found.kind === "invalid") {
          miss({ code: wanted, sentBack: back, byHand, times, again: false }, t("item.scanBad"));
        } else {
          onFound(found, back, times);
        }
      } catch (err) {
        miss(
          { code: wanted, sentBack: back, byHand, times, again: true },
          apiErrorMessage(err, t("item.findFailed")),
        );
      } finally {
        setAsking((n) => n - 1);
      }
    });
  }

  function miss(one: Omit<Missed, "text">, why: string) {
    setMissed((cur) => {
      const before = cur.find((m) => m.code === one.code && m.sentBack === one.sentBack);
      return [...cur.filter((m) => m !== before), {
        ...one, text: why, times: (before?.times ?? 0) + one.times,
      }];
    });
  }

  function take(wanted: string, byHand: boolean) {
    if (!couldBeUpc(wanted)) {
      miss({ code: wanted, sentBack, byHand, times: 1, again: false }, t("item.scanBad"));
    } else if (onRow) onRow(wanted, byHand ? "hand" : "scan");
    else look(wanted, sentBack, 1, byHand);
  }

  useScanner((scanned, before) => {
    if (fresh != null && !adding) return setFresh({ ...fresh, code: scanned });
    if (!onScan(scanned, before)) return;
    setCode("");
    take(scanned, false);
    if (!popupIsOpen()) focus();
  }, onScanStart);

  /** Typed whole, or from a scanner too slow to be told from a person. */
  function typed(wanted: string) {
    setCode("");
    take(wanted, true);
  }

  return (
    <>
      <div ref={box} className={styles.row} data-back={sentBack || undefined}>
        <SegmentedControl
          aria-label={t("invForm.way")} fullWidth
          value={sentBack ? "back" : "in"}
          onChange={(way) => { onSentBack(way === "back"); focus(); }}
          options={[
            { value: "in", label: t("invForm.received"), icon: <ReceivedIcon /> },
            { value: "back", label: t("bought.sentBack"), icon: <SentBackIcon />, tone: "warning" },
          ]}
        />
        <FindItem
          big scans value={code} onChange={setCode} onPick={pick} onCode={typed}
          asTyped={onRow != null} vendorId={vendorId}
          onNew={onRow ? undefined : ({ name, scan }) => openFresh({
            name: name ?? scan?.product?.name ?? "", code: scan?.code ?? "",
          })}
          button={t("itemList.addScanned")}
        />
      </div>
      <div className={styles.below}>
        <div className={styles.said} role="status">
          {slow ? t("invForm.lookingUp") : said}
        </div>
        {!onRow && (
          <div className={styles.ways}>
            {onMany && (
              <Button tone="secondary" onClick={onMany}>{t("invForm.scanMany")}</Button>
            )}
            <Button tone="secondary" onClick={() => openFresh(
              isName(text) ? { name: text } : { code: text },
            )}>
              {t("itemList.newItem")}
            </Button>
            <Button tone="secondary" onClick={() => onNoItem(true)}>
              {t("invForm.addStoreUse")}
            </Button>
            <Button tone="secondary" onClick={() => onNoItem(false)}>
              {t("invForm.addCharge")}
            </Button>
          </div>
        )}
      </div>
      <InvoiceNewItem
        draft={fresh} nameOf={nameOf}
        onChange={(change) => setFresh((cur) => cur && { ...cur, ...change })}
        onAdd={addFresh} onClose={() => setFresh(null)}
        busy={adding} onBusy={setAdding}
        focusAfter={() => {
          const to = after.current;
          after.current = "";
          return to === "line" ? newestBox()
            // Closed again: what was typed in the box is still there.
            : to === "box" || text ? input() : null;
        }}
      />
      {missed.map((one) => (
        <Alert key={`${one.code}${one.sentBack}`} tone="error">
          <strong className="ds-mono">{one.code}</strong>{" "}
          {one.times > 1 && <>{t("invForm.scannedTimes", { n: one.times })} </>}
          {one.text}
          <div className="ds-alert-actions">
            {one.again && (
              <Button
                size="sm"
                onClick={() => {
                  drop(one);
                  look(one.code, one.sentBack, one.times, one.byHand);
                  focus();
                }}
              >
                {t("bell.retry")}
              </Button>
            )}
            <Button
              size="sm" tone="secondary"
              aria-label={t("invForm.leaveOutOf", { code: one.code })}
              onClick={() => { drop(one); focus(); }}
            >
              {t("invForm.leaveOut")}
            </Button>
          </div>
        </Alert>
      ))}
    </>
  );
}
