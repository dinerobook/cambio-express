import {
  useCallback, useEffect, useEffectEvent, useRef, useState, type FormEvent,
} from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  groupPriceQuestion, lookupScanCode, type PriceBookItem, type ScanLookup,
} from "../api/catalog";
import { useToast } from "../components/ui";
import { t } from "../i18n";
import { apiErrorMessage } from "./api";
import { withChange, type ItemDraft } from "./itemForm";
import { showFirstError } from "./showFirstError";
import { afterScan } from "./useScanner";
import { useDirtyBaseline, useUnsavedGuard } from "./useUnsavedGuard";

/** What is wrong with the UPC as it stands. */
export interface WrongCode {
  code: string;
  text: string;
  /** The item that has it. */
  item?: PriceBookItem;
  /** Nobody could say, so Save asks the server itself. */
  unasked?: boolean;
}

/** A UPC scanned, or typed into the box on top, to find its item. */
export interface Asked {
  code: string;
  byHand: boolean;
  /** The item that was saved while this one waited. */
  after?: { id: number; again: boolean };
}

/** The boxes of one item, from the first key to Save, and what is asked
 *  about meanwhile: what the item's page and the Add item popup do the
 *  same way (components/ItemForm.tsx shows the boxes). */
export function useItemForm({
  existing, opened, unsaved, send, onSaved, onFree, onFound,
}: {
  /** null: a new one. */
  existing: PriceBookItem | null;
  /** The boxes as they are when it opens. */
  opened: ItemDraft;
  /** The question asked before what was typed is lost. */
  unsaved: string;
  send: (d: ItemDraft, wholeGroup: boolean) => Promise<{ item: PriceBookItem }>;
  /** `again`: saved, and another one is to follow. What it answers: the
   *  form stays, it is not being left. */
  onSaved: (again: boolean, saved: ItemDraft) => boolean;
  /** The UPC typed for a new item is nobody's. `onward`: Enter, on to
   *  the next box; no `found`: it was looked up before. */
  onFree?: (wanted: string, onward: boolean, found?: ScanLookup) => void;
  /** What came of the one that was asked about; `failed`: it could not be
   *  looked up. It says `forget()` when nothing more is to come of it. */
  onFound: (one: Asked, found: ScanLookup | null, failed: string) => void;
}) {
  const toast = useToast();
  const qc = useQueryClient();
  const [d, setDraft] = useState(opened);
  const set = (change: Partial<ItemDraft>) => setDraft((cur) => withChange(cur, change));
  // As it is when a lookup comes back, not when it left.
  const latest = useRef(d);
  useEffect(() => { latest.current = d; }, [d]);
  // A new item's UPC alone is no work to lose: the next scan replaces it.
  const { dirty, markSaved } = useDirtyBaseline(
    { ...d, costFrom: null, packCost: 0, ...(existing ? {} : { code: "" }) },
  );
  const [busy, setBusy] = useState(false);
  // From the press on Save until it is settled, the question about the
  // price group included: for what comes back meanwhile.
  const saving = useRef(false);
  // Save was pressed for what is in the boxes: refused, it is still the
  // item somebody wants, however little of it was typed.
  const tried = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const [groupAsk, setGroupAsk] = useState<
    { group: string; count: number; again: boolean } | null>(null);
  const guard = useUnsavedGuard(dirty && !busy, { message: unsaved });
  /** The <form>. */
  const box = useRef<HTMLFormElement>(null);
  // The UPC box: what was looked up last, and what was wrong with it.
  const checked = useRef(opened.code);
  const [wrong, setWrong] = useState<WrongCode | null>(null);
  const wrongNow = wrong?.code === d.code.trim() ? wrong : null;

  const focusBox = useCallback((name: string) => {
    const next = box.current?.elements.namedItem(name);
    if (next instanceof HTMLElement) next.focus();
  }, []);

  /** This UPC was looked up: it is nobody's. */
  function settleCode(code: string) {
    checked.current = code;
    setWrong(null);
  }

  // The one asked about last. While an item is being saved nothing is
  // answered: it is asked again once that is settled, saved or not, so
  // what is said then is about the boxes as they are.
  const asked = useRef<Asked | null>(null);
  const [finding, setFinding] = useState(false);
  const answer = useRef(onFound);
  useEffect(() => { answer.current = onFound; });
  async function ask(one: Asked) {
    asked.current = one;
    setFinding(true);
    let found: ScanLookup | null = null;
    let failed = "";
    try {
      found = await lookupScanCode(one.code, one.byHand);
    } catch (err) {
      failed = apiErrorMessage(err, t("item.findFailed"));
    }
    // Another one was asked about since, or the form is gone.
    if (asked.current !== one || saving.current || box.current == null) return;
    setFinding(false);
    answer.current(one, found, failed);
  }
  const forget = useCallback(() => {
    asked.current = null;
    setFinding(false); // its answer, still on the way, is nobody's
  }, []);
  const settled = !busy && groupAsk == null;
  const askAgain = useEffectEvent(() => {
    if (asked.current) void ask(asked.current);
  });
  useEffect(() => { if (settled) askAgain(); }, [settled]);

  // A new one for every item, so what was typed to find another item goes.
  const [turn, setTurn] = useState(0);

  /** The boxes are another item's, with nothing typed yet. */
  function startOver(next: ItemDraft) {
    latest.current = next;
    tried.current = false;
    setDraft(next);
    setTurn((n) => n + 1);
    settleCode(next.code);
    setError(null);
    markSaved();
  }

  /** The UPC box was left, or Enter pressed in it: whose UPC is this? */
  async function checkCode(onward: boolean) {
    const wanted = latest.current.code.trim();
    if (!wanted || wanted === existing?.pos_code) return setWrong(null);
    if (wanted === checked.current) {
      if (onward && wrong?.code !== wanted) onFree?.(wanted, onward);
      return;
    }
    checked.current = wanted;
    try {
      const found = await lookupScanCode(wanted);
      if (latest.current.code.trim() !== wanted) return;
      if (found.kind === "invalid") setWrong({ code: wanted, text: t("item.scanBad") });
      else if (found.item && found.item.id !== existing?.id) {
        setWrong({
          code: wanted, item: found.item,
          text: t("item.codeTaken", { name: found.item.name }),
        });
      } else {
        setWrong(null);
        onFree?.(wanted, onward, found);
      }
    } catch (err) {
      checked.current = ""; // the next Enter asks again
      if (latest.current.code.trim() !== wanted) return;
      setWrong({
        code: wanted, unasked: true, text: apiErrorMessage(err, t("item.findFailed")),
      });
    }
  }

  async function save(again: boolean, wholeGroup = false) {
    saving.current = true;
    tried.current = true;
    setBusy(true);
    setError(null);
    try {
      const { item } = await afterScan(send(d, wholeGroup));
      setGroupAsk(null);
      toast({
        message: t(existing ? "pb.itemSaved" : "pb.itemAdded", { name: item.name }),
        tone: "success",
      });
      void qc.invalidateQueries({ queryKey: ["catalog"] });
      if (asked.current) asked.current = { ...asked.current, after: { id: item.id, again } };
      // Whoever opened another item meanwhile stays there; a form that is
      // being left takes no second press.
      if (box.current == null || !onSaved(again, d)) return;
    } catch (err) {
      const why = apiErrorMessage(err, t("pb.saveFailed"));
      if (box.current == null) {
        // Its page was left meanwhile, and nothing there can say it.
        toast({
          message: t("pb.itemNotSaved", { name: d.name, why }), tone: "error", duration: 0,
        });
        return;
      }
      const question = groupPriceQuestion(err);
      if (question && !wholeGroup) {
        setGroupAsk({ ...question, again });
        setBusy(false);
        return;
      }
      setGroupAsk(null);
      setError(why);
      showFirstError(box.current);
    }
    saving.current = false;
    setBusy(false);
  }

  // "Save and add another" is no submit button: Enter in a box presses
  // the form's first one, and that is Save.
  const another = useRef(false);
  function saveAnother() {
    another.current = true;
    box.current?.requestSubmit();
    another.current = false;
  }

  function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    if (wrongNow && !wrongNow.unasked) {
      // Asked again: the item that had it may be gone since.
      checked.current = "";
      void checkCode(false);
      return focusBox("item-code");
    }
    const holds = box.current?.elements.namedItem("item-pack-units");
    if (d.packId != null && Number(d.packUnits) < 2) {
      setError(t("srv.packUnits"));
      if (holds instanceof HTMLInputElement) {
        holds.closest("details")?.setAttribute("open", "");
        holds.focus();
      }
      return;
    }
    void save(another.current);
  }

  return {
    d, set, setDraft, latest, turn, dirty, markSaved, guard, busy, error,
    wrong: wrongNow, checkCode, settleCode, startOver,
    box, focusBox, onSubmit, saveAnother, tried, asked, ask, forget, finding,
    groupAsk,
    /** Yes: every item of the price group gets this price. */
    saveGroup: () => { void save(groupAsk?.again ?? false, true); },
    leaveGroup: () => {
      saving.current = false;
      setGroupAsk(null);
    },
  };
}

export type ItemFormState = ReturnType<typeof useItemForm>;
