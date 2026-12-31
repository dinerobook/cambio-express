import {
  useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode,
} from "react";

import {
  lookupScanCode, useItemsNamed, type PriceBookItem, type ScanLookup,
} from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import {
  isName, isVendorNumber, looksLikeCode, type NewItemStart,
} from "../lib/findItem";
import { fmtMoney2 } from "../lib/formatters";
import { hasPermission } from "../lib/permissions";
import { useDebouncedValue } from "../lib/useDebouncedValue";
import { useSuggestKeys } from "../lib/useSuggestKeys";
import { BarcodeIcon } from "./InvoiceIcons";
import { SuggestList, SuggestRow, SuggestStatus } from "./SuggestList";
import { Button, Field, Input } from "./ui";
import styles from "./FindItem.module.css";
import { useT } from "../i18n";

// The one box that finds an item of the store, wherever one is asked for
// (owner, 2026-12-28): an item's page, Add item, a category, a price group,
// Count stock, a purchase invoice, "A pack of". Part of a UPC or of a name opens
// the matching items under it; a click takes one. Enter on a whole UPC is
// that UPC, as a scanner sends it; Enter on a name takes the first match.
// The vendor's own number for an item finds it too, typed, never scanned.
// What is not in the store can be added from the same list.

/** The box with its list, and its button beside it: two cells of the
 *  row they are put in. */
export function FindItem({
  label, hint, error, value, onChange, onPick, onCode, asTyped = false,
  vendorId = null, onNew, button,
  busy = false, big = false, scans = false, className,
}: {
  /** Left out: "Scan an item, or type its UPC or name". */
  label?: string;
  hint?: ReactNode;
  error?: ReactNode;
  value: string;
  onChange: (next: string) => void;
  /** An item of the list. */
  onPick: (item: PriceBookItem) => void;
  /** A UPC to look up, typed whole (`lookupScanCode` by hand). */
  onCode: (code: string) => void;
  /** What is typed is handed over as it is: nobody asks what it is. */
  asTyped?: boolean;
  /** Of an invoice: a vendor's number is this one's. */
  vendorId?: number | null;
  /** "Add as a new item" under the list; left out = none here. */
  onNew?: (start: NewItemStart) => void;
  button: string;
  busy?: boolean;
  /** The box a page starts at. */
  big?: boolean;
  /** It is where the page's scans go (`useScanner`); any other box keeps
   *  only what is scanned into it. */
  scans?: boolean;
  /** Of the button. */
  className?: string;
}) {
  const t = useT();
  const id = useId();
  const box = useRef<HTMLSpanElement>(null);
  // What stood in the box when a person opened the list. Other words that
  // come into it (a scan that waits, a refused one) open nothing.
  const [openFor, setOpenFor] = useState<string | null>(null);
  const open = openFor === value;
  const setOpen = (on: boolean) => setOpenFor(on ? value : null);
  // A whole UPC was asked for and the list is only of ones that begin
  // like it, or it could not be asked.
  const [said, setSaid] = useState({ about: "", text: "" });
  const [asking, setAsking] = useState(false);
  // The list was there when the button beside it was pressed, which
  // closes it before the click arrives.
  const shown = useRef(false);

  const text = value.trim();
  const now = useRef(text);
  useEffect(() => { now.current = text; }, [text]);
  const canSearch = hasPermission("catalog", "read");
  const named = isName(text);
  const searches = canSearch && text.length >= 2;
  const settled = useDebouncedValue(text) === text;
  const items = useItemsNamed(text, searches && settled);
  const rows = searches && settled ? items.data?.rows ?? [] : [];
  // A scanner's digits are gone again before the list would say anything.
  const showList = open && searches && (named || settled);
  // A vendor's number is asked about like a UPC, also with letters in it:
  // two vendors may have the same one.
  const theirs = rows.some((item) => isVendorNumber(item, text));
  const numbered = !named || theirs;
  const keys = useSuggestKeys<PriceBookItem>({
    rows, open: showList, close: () => setOpen(false), pick,
    first: numbered ? -1 : 0,
  });

  const input = () => box.current?.querySelector("input");

  function pick(item: PriceBookItem) {
    setOpen(false);
    keys.unmark();
    onPick(item);
  }

  /** Looks the typed UPC up while its list is open; null = it changed
   *  since, it could not be asked, or its page is gone or being saved
   *  (`inert`): the UPC stays in the box. */
  async function ask(byHand: boolean): Promise<ScanLookup | null> {
    setAsking(true);
    try {
      const found = await lookupScanCode(text, byHand, vendorId);
      const at = box.current;
      return at && !at.closest("[inert]") && now.current === text ? found : null;
    } catch (err) {
      setSaid({ about: text, text: apiErrorMessage(err, t("item.findFailed")) });
      return null;
    } finally {
      setAsking(false);
    }
  }

  /** Enter while the list shows items that begin like it: the one that is
   *  exactly this, else the list stays to choose from. */
  async function exact() {
    const found = await ask(true);
    if (found?.item) pick(found.item);
    else if (found) setSaid({ about: text, text: t("find.notExact") });
  }

  async function asNew() {
    if (named && !looksLikeCode(text)) {
      setOpen(false);
      onNew?.({ name: text });
      return;
    }
    // As a new item it is a UPC, whatever a vendor's number says.
    const scan = await ask(false);
    if (scan?.item) pick(scan.item);
    else if (scan?.kind === "invalid") setSaid({ about: text, text: t("item.scanBad") });
    else if (scan) {
      setOpen(false);
      onNew?.({ scan });
    }
  }

  function enter(listed: boolean) {
    input()?.focus(); // from the button too
    if (!text || busy || asking) return;
    if (searches && !numbered) {
      if (listed && rows.length > 0) return pick(rows[Math.max(keys.active, 0)]);
      setOpen(true);
      if (!settled || items.isLoading || rows.length > 0) return;
      // Nothing is called that: the next one typed takes its place.
      if (!looksLikeCode(text)) return input()?.select();
    } else if (!asTyped && ((listed && rows.length > 0) || theirs)) {
      // (Nobody's alone, it is for the person to choose: never a new item.)
      setOpen(true);
      return void exact();
    }
    setOpen(false);
    onCode(text);
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (keys.onKeyDown(e) || e.key !== "Enter") return;
    e.preventDefault(); // a scanner's Enter, never the form's Save
    enter(showList);
  }

  return (
    <>
      <Field
        label={label ?? t(canSearch ? "find.label" : "find.labelUpc")}
        hint={hint} error={error}
      >
        <SuggestList
          id={id} open={showList} onOpenChange={setOpen} label={t("find.matches")}
          footer={onNew && settled && !items.isLoading && (
            <Button
              size="sm" tone="secondary" busy={asking}
              style={{ whiteSpace: "normal" }}
              onClick={() => { void asNew(); }}
            >
              {t("find.addNew", { text })}
            </Button>
          )}
          box={(
            <span ref={box} className={big ? `${styles.box} ${styles.big}` : styles.box}>
              <BarcodeIcon />
              <Input
                type="text" value={value} maxLength={80}
                data-scan-box={scans ? "" : undefined}
                data-own-scan={scans ? undefined : ""}
                placeholder={label == null ? undefined
                  : t(canSearch ? "find.placeholder" : "find.placeholderUpc")}
                autoComplete="off" autoCorrect="off" spellCheck={false}
                role="combobox" aria-autocomplete="list"
                aria-expanded={showList} aria-controls={showList ? id : undefined}
                aria-activedescendant={showList && keys.active >= 0
                  ? `${id}-${keys.active}` : undefined}
                onChange={(e) => {
                  onChange(e.target.value);
                  setOpenFor(e.target.value);
                  keys.unmark();
                }}
                onFocus={() => setOpen(true)}
                onKeyDown={onKeyDown}
              />
            </span>
          )}
        >
          {said.about === text && said.text !== "" && (
            <SuggestStatus>{said.text}</SuggestStatus>
          )}
          {items.isError ? (
            <SuggestStatus>{apiErrorMessage(items.error, t("item.findFailed"))}</SuggestStatus>
          ) : !settled || items.isLoading ? (
            <SuggestStatus>{t("transfer.searching")}</SuggestStatus>
          ) : rows.length === 0 ? (
            <SuggestStatus>{t("find.none", { text })}</SuggestStatus>
          ) : rows.map((item, i) => (
            <SuggestRow
              key={item.id} id={`${id}-${i}`}
              name={item.name}
              meta={(
                <>
                  <span className="ds-mono">{item.pos_code}</span>
                  {!item.price_required && <> · {fmtMoney2(item.price)}</>}
                  {isVendorNumber(item, text) && item.pos_code !== text && (
                    <>
                      {" "}· {t("item.vendorNumber")}: {item.item_number}
                      {item.vendor_name && ` (${item.vendor_name})`}
                    </>
                  )}
                </>
              )}
              active={keys.active === i}
              // A list that opens under a resting mouse marks nothing: Enter
              // is about the UPC in the box.
              onMark={() => { if (!numbered) keys.mark(i); }}
              onPick={() => pick(item)}
            />
          ))}
        </SuggestList>
      </Field>
      <Button
        size={big ? "lg" : undefined} tone="secondary"
        className={big ? `${styles.bigButton} ${className ?? ""}` : className}
        busy={busy} disabled={!text}
        onPointerDown={() => { shown.current = showList; }}
        onClick={() => { enter(shown.current); shown.current = false; }}
      >
        {button}
      </Button>
    </>
  );
}
