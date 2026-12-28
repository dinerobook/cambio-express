import {
  useCallback, useEffect, useId, useImperativeHandle, useRef, useState,
  type KeyboardEvent, type Ref,
} from "react";

import {
  lookupScanCode, useItemsNamed, type PriceBookItem, type ScanLookup,
} from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import { fmtMoney2 } from "../lib/formatters";
import {
  NO_ITEM, type LineDraft, type NewItemDraft, type NewItemPart,
} from "../lib/invoiceLines";
import { hasPermission } from "../lib/permissions";
import { useDebouncedValue } from "../lib/useDebouncedValue";
import { useInTurn } from "../lib/useInTurn";
import { useScanner } from "../lib/useScanner";
import { useSuggestKeys } from "../lib/useSuggestKeys";
import { BarcodeIcon, ReceivedIcon, SentBackIcon } from "./InvoiceIcons";
import { InvoiceNewItem } from "./InvoiceNewItem";
import { SuggestList, SuggestRow, SuggestStatus } from "./SuggestList";
import { Alert, Button, Input, SegmentedControl } from "./ui";
import styles from "./InvoiceScan.module.css";
import { useT } from "../i18n";

// The one box everything goes through on a purchase invoice: a barcode
// scanner types the number under the barcode and presses Enter, a person
// may type that number, or the item's name and pick it from the list. What
// no box finds goes in with the buttons under it: a new item, a charge.
// What was scanned goes on the invoice at once, wherever the cursor was;
// only what could not be looked up waits here, so nothing scanned is lost.

/** A scan that could not be looked up. It stays until it is dealt with:
 *  the next good scan must not hide it. */
interface Missed {
  code: string;
  sentBack: boolean;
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

const hasLetter = (text: string) => /\p{L}/u.test(text);
/** A code with letters in it, not a name ("7up"). */
const looksLikeCode = (text: string) =>
  !/\s/.test(text) && text.replace(/\D/g, "").length >= 4;

const isTyping = (el: EventTarget | null) =>
  el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement;

export function InvoiceScan({
  sentBack, onSentBack, onFound, onWaiting, onScanStart, onScan, onCharge,
  onMany, isOn, nameOf, newestBox, said, ref,
}: {
  /** Which way the next scan goes. */
  sentBack: boolean;
  onSentBack: (back: boolean) => void;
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
  /** Two more buttons under the box: not while one only scans. */
  onCharge?: () => void;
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
  const listId = useId();
  const box = useRef<HTMLDivElement>(null);
  const [code, setCode] = useState("");
  const [open, setOpen] = useState(false);
  const [missed, setMissed] = useState<Missed[]>([]);
  const [fresh, setFresh] = useState<NewItemDraft | null>(null);
  // Its number is being looked up: the next scan is the next item.
  const [adding, setAdding] = useState(false);
  // Where the cursor goes when that popup closes.
  const after = useRef<"" | "line" | "box">("");
  // The list was there when the button beside it was pressed, which
  // closes it before the click arrives.
  const shown = useRef(false);
  const [asking, setAsking] = useState(0);
  // What a code was the last time: a case scanned ten times is asked for
  // once, so the other nine wait for nobody.
  const known = useRef(new Map<string, ScanLookup>());
  const text = code.trim();
  const waiting = text !== "" || missed.length > 0 ? "box" : asking > 0 ? "looking" : "";
  // Said only when it takes a while: most answers are there at once.
  const slow = useDebouncedValue(asking > 0, 400) && asking > 0;
  useEffect(() => onWaiting(waiting), [onWaiting, waiting]);

  const input = () => box.current?.querySelector("input") ?? null;
  const focus = useCallback(() => input()?.focus(), []);
  useImperativeHandle(ref, () => ({ focus, input }), [focus]);

  useScanner((scanned, before) => {
    if (fresh != null && !adding) return setFresh({ ...fresh, code: scanned });
    if (!onScan(scanned, before)) return;
    setCode("");
    setOpen(false);
    look(scanned, sentBack, 1);
    if (!document.querySelector("[role=dialog]")) focus();
  }, onScanStart);

  // Digits typed while the cursor is on a button (+ of a line, Remove)
  // are meant for here: they would do nothing there.
  useEffect(() => {
    function onKey(e: globalThis.KeyboardEvent) {
      if (!/^\d$/.test(e.key) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (isTyping(e.target) || document.querySelector("[role=dialog]")) return;
      if (e.target instanceof HTMLSelectElement
        && [...e.target.options].some((o) => o.text.trim().startsWith(e.key))) return;
      focus();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [focus]);

  // ── By its name ──
  const canSearch = hasPermission("catalog", "read");
  const named = canSearch && hasLetter(text) && text.length >= 2;
  const settled = useDebouncedValue(text);
  const items = useItemsNamed(settled, named && settled === text);
  const rows = named && settled === text ? items.data?.rows ?? [] : [];
  const keys = useSuggestKeys<PriceBookItem>({
    rows, open: open && named, close: () => setOpen(false), pick, first: 0,
  });

  function pick(item: PriceBookItem) {
    setCode("");
    setOpen(false);
    keys.unmark();
    focus();
    // In its turn: a scan still on its way goes on first.
    void inTurn(async () => onFound({
      code: item.pos_code, kind: "custom", note: "", item, product: null,
      register_item: null,
    }, sentBack, 1));
  }

  // ── By hand ──
  function openFresh() {
    setOpen(false);
    setFresh({ ...NO_ITEM, ...(hasLetter(text) ? { name: text } : { code: text }) });
  }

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
  function look(wanted: string, back: boolean, times: number) {
    setAsking((n) => n + 1);
    void inTurn(async () => {
      try {
        const had = known.current.get(wanted);
        const found = had?.item && isOn(had.item.id) ? had : await lookupScanCode(wanted);
        known.current.set(wanted, found);
        if (found.kind === "invalid") {
          miss(wanted, back, t("item.scanBad"), false, times);
        } else {
          onFound(found, back, times);
        }
      } catch (err) {
        miss(wanted, back, apiErrorMessage(err, t("item.findFailed")), true, times);
      } finally {
        setAsking((n) => n - 1);
      }
    });
  }

  function miss(wanted: string, back: boolean, why: string, again: boolean, times: number) {
    setMissed((cur) => {
      const before = cur.find((m) => m.code === wanted && m.sentBack === back);
      return [...cur.filter((m) => m !== before), {
        code: wanted, sentBack: back, text: why, again,
        times: (before?.times ?? 0) + times,
      }];
    });
  }

  function go(listed: boolean) {
    focus(); // from the button too
    if (!text) return;
    if (named) {
      if (listed && rows.length > 0) return pick(rows[Math.max(keys.active, 0)]);
      setOpen(true);
      if (settled !== text || items.isLoading || rows.length > 0) return;
      if (!looksLikeCode(text)) {
        // Nothing is called that: the next scan or name takes its place.
        input()?.select();
        return;
      }
    } else if (!/\d/.test(text)) {
      setCode("");
      return miss(text, sentBack, t("item.scanBad"), false, 1);
    }
    setCode("");
    setOpen(false);
    look(text, sentBack, 1);
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (keys.onKeyDown(e) || e.key !== "Enter") return;
    e.preventDefault();
    go(open);
  }

  const label = t(canSearch ? "invForm.scanOrName" : "invForm.scanLabel");
  const showList = open && named;
  return (
    <>
      <div className={styles.row} data-back={sentBack || undefined}>
        <SegmentedControl
          aria-label={t("invForm.way")} fullWidth
          value={sentBack ? "back" : "in"}
          onChange={(way) => { onSentBack(way === "back"); focus(); }}
          options={[
            { value: "in", label: t("invForm.received"), icon: <ReceivedIcon /> },
            { value: "back", label: t("bought.sentBack"), icon: <SentBackIcon />, tone: "warning" },
          ]}
        />
        <div className={styles.box} ref={box}>
          <label className="ds-field__label" htmlFor={`${listId}-box`}>{label}</label>
          <SuggestList
            id={listId} open={showList} onOpenChange={setOpen}
            label={t("invForm.itemsNamed")}
            footer={!looksLikeCode(text) && settled === text && !items.isLoading && (
              <Button
                size="sm" tone="secondary" style={{ whiteSpace: "normal" }}
                onClick={openFresh}
              >
                {t("invForm.newNamed", { name: text })}
              </Button>
            )}
            box={(
              <span className={styles.input}>
                <BarcodeIcon />
                <Input
                  id={`${listId}-box`} type="text" value={code} maxLength={80}
                  data-scan-box=""
                  autoComplete="off" autoCorrect="off" spellCheck={false}
                  role="combobox" aria-autocomplete="list"
                  aria-expanded={showList} aria-controls={showList ? listId : undefined}
                  aria-activedescendant={
                    showList && rows.length > 0 ? `${listId}-${keys.active}` : undefined
                  }
                  onChange={(e) => {
                    setCode(e.target.value);
                    setOpen(true);
                    keys.unmark();
                  }}
                  onFocus={() => setOpen(true)}
                  onKeyDown={onKeyDown}
                />
              </span>
            )}
          >
            {items.isError ? (
              <SuggestStatus>{apiErrorMessage(items.error, t("item.findFailed"))}</SuggestStatus>
            ) : settled !== text || items.isLoading ? (
              <SuggestStatus>{t("transfer.searching")}</SuggestStatus>
            ) : rows.length === 0 ? (
              <SuggestStatus>{t("invForm.noItemNamed", { name: text })}</SuggestStatus>
            ) : rows.map((item, i) => (
              <SuggestRow
                key={item.id} id={`${listId}-${i}`}
                name={item.name}
                meta={(
                  <>
                    <span className="ds-mono">{item.pos_code}</span>
                    {!item.price_required && <> · {fmtMoney2(item.price)}</>}
                  </>
                )}
                active={keys.active === i}
                onMark={() => keys.mark(i)}
                onPick={() => pick(item)}
              />
            ))}
          </SuggestList>
        </div>
        <Button
          size="lg" tone="secondary" className={styles.add}
          disabled={!text}
          onPointerDown={() => { shown.current = open; }}
          onClick={() => { go(shown.current); shown.current = false; }}
        >
          {t("itemList.addScanned")}
        </Button>
      </div>
      <div className={styles.below}>
        <div className={styles.said} role="status">
          {slow ? t("invForm.lookingUp") : said}
        </div>
        {onMany && (
          <Button tone="secondary" onClick={onMany}>{t("invForm.scanMany")}</Button>
        )}
        <Button tone="secondary" onClick={openFresh}>{t("itemList.newItem")}</Button>
        {onCharge && (
          <Button tone="secondary" onClick={onCharge}>{t("invForm.addCharge")}</Button>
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
                  look(one.code, one.sentBack, one.times);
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
