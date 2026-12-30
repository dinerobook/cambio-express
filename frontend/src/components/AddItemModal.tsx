import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";

import { createItem, type PriceBookItem, type ScanLookup } from "../api/catalog";
import type { FindNotice, NewItemStart } from "../lib/findItem";
import {
  bodyOf, EMPTY_ITEM, firstCount, repeatOf, type ItemArrival,
  type ItemDraft,
} from "../lib/itemForm";
import { useItemForm, type Asked } from "../lib/useItemForm";
import { ItemForm } from "./ItemForm";
import { ScanBox, ScanNotice } from "./ScanBox";
import { Button, Checkbox, ConfirmDialog, Modal, ModalActions } from "./ui";
import styles from "./AddItemModal.module.css";
import { t, useT } from "../i18n";

// Add item, over the page it was asked on (owner, 2026-12-30: "medium
// ya large popup ... takay usko redirect nahi hona phare"): the price
// book, a category or price group, Count stock, an open item. The box on
// top only finds: a UPC the store does not have goes into the item's own
// UPC box, with the name when the shared products know it; one that is an
// item already says whose it is. Nothing here leaves the page by itself.

/** What a lookup says about a UPC the store does not sell yet. */
function noticeOf(found: ScanLookup): FindNotice {
  if (found.kind === "invalid") return { tone: "error", text: t("item.scanBad") };
  return found.product
    ? { tone: "success", text: t("item.scanKnown") }
    : { tone: "warning", text: t("item.scanUnknown") };
}

/** The first box that is still the person's to fill. */
const firstBox = ({ scan, name }: NewItemStart) => (
  name ? { box: "item-code" }
    : scan ? { box: scan.product?.name ? "item-department" : "item-name" }
      : null);

/** Mounted while it is open. */
export function AddItemModal({ start = {}, boxes, back, onClose, focusAfter }: {
  /** What was scanned or typed on the page. */
  start?: NewItemStart;
  /** Boxes every item added here starts with: the category or price
   *  group it is added from. */
  boxes?: Partial<ItemDraft>;
  /** Where the page of an item opened from here goes back to; the Price
   *  book when it is not said. */
  back?: string;
  onClose: () => void;
  /** The box to go to when it closes; else what opened it. */
  focusAfter?: () => HTMLElement | null;
}) {
  useT(); // re-render on a language switch
  const navigate = useNavigate();
  const { pathname, search } = useLocation();

  // What the last lookup filled in, so another UPC takes it out again
  // and never what a person typed.
  const known = ({ scan }: NewItemStart) => ({
    name: scan?.product?.name ?? "", size: scan?.product?.size ?? "",
  });
  const filled = useRef(known(start));

  // The box on top, and what the last find said.
  const [typed, setTyped] = useState("");
  const [notice, setNotice] = useState<FindNotice | null>(
    () => (start.scan ? noticeOf(start.scan) : null));
  const scanBox = useRef<HTMLDivElement>(null);
  const [startAt, setStartAt] = useState(() => firstBox(start));
  useEffect(() => {
    if (startAt?.box === "scan") scanBox.current?.querySelector("input")?.focus();
  }, [startAt]);

  // The UPC asked about last (`f.asked`) is kept until it is in the boxes
  // or its answer needs nothing more. While there is one it is the next
  // item: the popup does not close when the item before it is saved, and
  // the boxes are its own.
  /** The line under the box on top: one that waits stays said. */
  const say = (next: FindNotice | null) => { if (!f.asked.current) setNotice(next); };

  // "Repeat last values" copies the item saved just before this one.
  const [last, setLast] = useState<ItemDraft | null>(null);
  const [repeat, setRepeat] = useState(false);

  /** The boxes as the item after `before` finds them. */
  function startAfter(before: ItemDraft | null) {
    filled.current = known({});
    f.startOver(repeat && before ? repeatOf(before) : {
      ...EMPTY_ITEM, ...boxes,
      // The items of a price group cost the same, and the page behind may
      // not have heard yet that the last one changed it.
      ...(before && boxes?.priceGroupId && before.priceGroupId === boxes.priceGroupId
        && { price: before.price }),
    });
  }

  const f = useItemForm({
    existing: null,
    opened: useState((): ItemDraft => {
      const { name, size } = known(start);
      return {
        ...EMPTY_ITEM, ...boxes,
        code: start.scan?.code ?? "", name: start.name ?? name, size,
      };
    })[0],
    unsaved: t("item.newUnsaved"),
    send: (d, wholeGroup) =>
      createItem({ ...bodyOf(d, wholeGroup), in_stock: firstCount(d) }),
    onSaved: (again, saved) => {
      if (!again && f.asked.current == null) {
        onClose();
        return false;
      }
      setLast(saved);
      startAfter(saved);
      setNotice(null);
      setStartAt({ box: "scan" });
      return true;
    },
    onFree: (wanted, onward, found) => {
      if (found) {
        take(found, wanted);
        if (f.asked.current?.code === wanted) f.forget();
        say(noticeOf(found));
      }
      if (onward) f.focusBox(nextBox());
    },
    onFound,
  });
  const { latest, set, dirty } = f;

  // The question before what was typed is lost: to close, or to make room
  // for another item.
  const [toOther, setToOther] = useState(false);
  function close() {
    setToOther(false);
    f.guard.confirmLeave(onClose);
  }

  // What a lookup filled in is no work to lose either.
  const typedSome = useRef(dirty);
  useEffect(() => { typedSome.current = dirty; }, [dirty]);
  function fill(change: Partial<ItemDraft>) {
    set(change);
    if (!typedSome.current) f.markSaved();
  }

  const nextBox = () => (
    latest.current.name.trim() || filled.current.name ? "item-department" : "item-name");

  /** Its page. Something typed here, or on the page behind, is asked
   *  about first; the page of that very item is there already. */
  function openItem(item: PriceBookItem) {
    const page = `/price-book/${item.id}`;
    if (page === pathname) return close();
    navigate(page, {
      state: { back, found: true } satisfies ItemArrival,
      // The browser's Back is not to open the popup again.
      replace: new URLSearchParams(search).has("add"),
    });
  }

  /** Picked from the list, or the one that has the UPC. */
  function isThere(item: PriceBookItem) {
    f.forget();
    setTyped("");
    setNotice({ tone: "info", item, text: t("item.inStore", { name: item.name }) });
  }

  /** What came of a UPC goes into the form: the UPC, and the name and the
   *  size when the shared products know them and nobody typed one. */
  function take(found: ScanLookup, wanted: string) {
    const own = (now: string, was: string) => (was && now === was ? "" : now);
    const name = own(latest.current.name, filled.current.name);
    const size = own(latest.current.size, filled.current.size);
    const its = known({ scan: found });
    filled.current = {
      name: name.trim() ? "" : its.name, size: size.trim() ? "" : its.size,
    };
    const code = found.code || wanted;
    f.settleCode(code);
    flushSync(() => fill({
      code, name: name.trim() ? name : its.name, size: size.trim() ? size : its.size,
    }));
    // Somebody is there already: what they type now is the name, not
    // something behind the one that just came.
    const at = document.activeElement;
    if (filled.current.name && at instanceof HTMLInputElement
      && at.name === "item-name" && at.form === f.box.current) at.select();
  }

  /** Somebody is typing an item already, and it is not this one. */
  function isAnother({ name, scan }: NewItemStart) {
    const its = latest.current;
    const named = its.name.trim() !== "" && its.name !== filled.current.name;
    return (named || typedSome.current || f.tried.current) && (name != null
      ? its.name.trim() !== ""
      : its.code.trim() !== "" && its.code.trim() !== scan?.code);
  }

  /** Into the boxes; what it answers is the one to go on with. */
  function fillIn({ name, scan }: NewItemStart): string {
    f.forget();
    if (scan) {
      take(scan, "");
      setNotice(noticeOf(scan));
      return nextBox();
    }
    // A name the shared products gave belongs to the UPC beside it: with
    // another name, that UPC and its size are another product's.
    const was = filled.current;
    const others = was.name !== "";
    if (others) {
      filled.current = known({});
      f.settleCode("");
    }
    set({
      name, ...(others && {
        code: "", size: latest.current.size === was.size ? "" : latest.current.size,
      }),
    });
    setNotice(null);
    return "item-code";
  }

  /** "Add as a new item", from the list or the line under the box. */
  function addNew(next: NewItemStart) {
    setTyped("");
    if (!isAnother(next)) return f.focusBox(fillIn(next));
    setToOther(true);
    f.guard.confirmLeave(() => {
      startAfter(last);
      setStartAt({ box: fillIn(next) });
    });
  }

  function onFound(one: Asked, found: ScanLookup | null, failed: string) {
    if (!found || found.kind === "invalid") {
      f.forget();
      setTyped(one.code);
      setNotice(found ? noticeOf(found) : { tone: "error", text: failed });
    } else if (found.item && found.item.id === one.after?.id) {
      // It was typed by hand while it waited: it is the item just saved.
      f.forget();
      if (!one.after.again && !typedSome.current) onClose();
    } else if (found.item) isThere(found.item);
    else if (isAnother({ scan: found })) {
      setTyped("");
      setNotice({
        tone: "warning", start: { scan: found },
        text: t("itemList.notInBook", { code: one.code }),
      });
    } else addNew({ scan: found });
  }

  function codeTyped(code: string) {
    say(null);
    const was = filled.current;
    const { name, size } = latest.current;
    filled.current = known({});
    fill({
      code,
      name: was.name && name === was.name ? "" : name,
      size: was.size && size === was.size ? "" : size,
    });
  }

  return (
    <Modal
      open size="xl" title={t("pb.addItemTitle")} disabled={f.busy}
      onClose={close} focusAfter={focusAfter}
    >
      {/* While an item is being saved only a scan is heard. */}
      <div className={styles.scan} inert={f.busy}>
        <ScanBox
          ref={scanBox} value={typed} onChange={setTyped} busy={f.finding}
          onPick={isThere} onNew={addNew}
          onCode={(code, byHand) => {
            setNotice(null);
            void f.ask({ code, byHand });
          }}
          onScanStart={() => { const was = latest.current; return () => f.setDraft(was); }}
          button={t("item.find")}
        >
          <Checkbox
            checked={repeat}
            onChange={(next) => {
              setRepeat(next);
              if (next && last && !dirty) {
                f.setDraft({ ...repeatOf(last), code: f.d.code });
                f.markSaved();
              }
            }}
          >
            {t("item.repeat")}
            <span className={styles.note}>{t("item.repeatNote")}</span>
          </Checkbox>
        </ScanBox>
        {notice && <ScanNotice notice={notice} onNew={addNew} onOpen={openItem} />}
      </div>
      <ItemForm
        existing={null} form={f} label={t("pb.addItemTitle")}
        onCode={codeTyped} onOpen={openItem} startAt={startAt}
      >
        <ModalActions>
          <Button tone="secondary" disabled={f.busy} onClick={close}>
            {t("common.cancel")}
          </Button>
          <Button tone="secondary" disabled={f.busy} onClick={f.saveAnother}>
            {t("item.saveAnother")}
          </Button>
          <Button type="submit" busy={f.busy}>{t("pb.addItemTitle")}</Button>
        </ModalActions>
      </ItemForm>
      <ConfirmDialog
        {...f.guard.dialogProps}
        confirmLabel={t(toOther ? "item.addOther" : "item.closeUnsaved")}
      />
    </Modal>
  );
}
