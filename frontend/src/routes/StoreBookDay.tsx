import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  pullStoreBookRegister, restoreStoreBookField, setStoreBookLock,
  updateStoreBookDay, updateStoreBookLine, useStoreBookDay, storeBookLabel,
  type StoreBookCardBrandList, type StoreBookCardBrand,
  type StoreBookDay as StoreBookSheet, type StoreBookField,
  type StoreBookRegisterDay, type StoreBookRegisterItem,
} from "../api/storebook";
import {
  InfoTip,
  Alert, Button, ButtonLink, Card, ConfirmDialog, Disclosure, ErrorState,
  Field, InfoList, InfoRow, Input, MoneyInput, PageShell, PageSkeleton,
  PeriodStepper, Pill, Textarea, useToast,
} from "../components/ui";
import {
  ColumnHeader, DayStepLabel, DayToolbar, LockButton, OverShortReadout,
  type ColumnTone,
} from "../components/DayBookChrome";
import { canDo } from "../lib/access";
import { ApiError, apiErrorMessage } from "../lib/api";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { useInTurn } from "../lib/useInTurn";
import { OWN_SECTION } from "../lib/storeBookLines";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import {
  addDaysIso, formatDateTime, formatDayLabel, formatTime, todayIso,
} from "../lib/datetime";
import styles from "./StoreBookDay.module.css";
import { PageCrumbs } from "../components/PageCrumbs";
import { RegisterFigure } from "../components/RegisterFigure";
import StoreBookLines from "../components/StoreBookLines";
import { tn, useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// /app/store-book/day?date=YYYY-MM-DD — one store day.
//
// Two columns that balance: In and Out. over/short is Out − In and it
// is the point of the page, so it recomputes as you type rather than
// on save. Each card ends with "Add line" and "Edit lines"
// (components/StoreBookLines.tsx).
//
// The frame is the one the MSB daily book uses (DayBookChrome): a
// sticky toolbar with the day stepper dead centre and over/short +
// lock on the right, and a sticky total on top of each column.
//
// The layout comes from the API (`layout`), not from a copy here —
// a new field on the sheet appears without a frontend change.
//
// The register's day close (`register_day`, stores with the feed
// switched on): opening a day whose register figures the sheet has
// not taken takes them, with no button to press. An empty box is
// filled; a box somebody typed in keeps its number, and the
// register's figure shows under it, green when the two agree and red
// when they differ. Every line the register fills shows its figure,
// 0.00 when nothing came (owner, 2026-12-11); a line it never fills
// (Opening balance, Closing cash, a line with no department on it)
// shows nothing under the box.
//
// From the day's transactions, never put in a box (owner, 2026-12-16):
// the register strip says whether they add up to the register's sales
// (S4); Cards and Gas POS cards open into their card brands (P5); and
// the Out column ends with what Chevron owes back for its Rewards
// discount (P8), in no total. A day before the register Daily book was
// switched on has no `register_day`, so none of it shows (P16).

// MoneyInput works in DOLLARS; the API and the totals work in
// cents. These two are the only place the boundary is crossed.
function centsToDollars(cents: number): number {
  return cents / 100;
}
function dollarsToCents(dollars: number): number {
  return Math.round((dollars || 0) * 100);
}

const COLUMN_TONE: Record<string, ColumnTone> = {
  sales: "accent", tenders: "info", deposit: "neutral",
};

const NOTES_KEY = "notes";
const NOTES_MAX = 2000;
// The counted cash line; the day page shows what it needs to balance.
const CLOSING_CASH = "closing_cash";
const OPENING_BALANCE = "opening_balance";
// The group holding Taxable and Non tax, where the department sums
// button sits.
const SALES_SECTION = "sales";
const PAID_OUT_SECTION = "paid_out";

/** A box as it was when its save was asked for: that figure goes, also
 *  on a second try, and a later one waits for its own save. */
type SentBox = {
  key: string;
  /** Saved together with the boxes of the same row (fuel's gallons
   *  beside its money). */
  row: string;
  stamp: number | undefined;
  kind: "notes" | "count" | "money";
  /** null: left empty, so it takes the register's figure. */
  value: string | number | null;
};

function bodyOf(boxes: SentBox[]): Parameters<typeof updateStoreBookDay>[1] {
  const of = (kind: SentBox["kind"]) => boxes.filter((b) => b.kind === kind);
  const pairs = (list: SentBox[]) => Object.fromEntries(
    list.map((b) => [b.key, b.value == null ? null : Number(b.value)]));
  const body: Parameters<typeof updateStoreBookDay>[1] = {};
  for (const b of of("notes")) body.notes = String(b.value);
  if (of("money").length) body.values = pairs(of("money"));
  if (of("count").length) body.counts = pairs(of("count"));
  return body;
}

/** The server said no to the figure itself: sent again it is refused
 *  again. Signed out or too many tries is not that. */
function isRefusal(err: unknown): boolean {
  return err instanceof ApiError && err.status >= 400 && err.status < 500
    && ![401, 408, 429].includes(err.status);
}

/** Worked out from other lines on the server: shown, never typed. */
function isWorked(field: StoreBookField): boolean {
  return field.worked === true;
}

const NO_ZEROS: ReadonlySet<string> = new Set();

export default function StoreBookDay() {
  const t = useT();
  const [sp, setSP] = useSearchParams();
  const day = sp.get("date") || todayIso();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();

  const { data, isLoading, isError, refetch } = useStoreBookDay(day);
  const groupIdBase = useId();

  // Local edit buffer. MoneyInput is a controlled number field, so
  // money is held in dollars; counts stay strings. A box is saved
  // when the cursor leaves its row.
  const [money, setMoney] = useState<Record<string, number>>({});
  const [counts, setCounts] = useState<Record<string, string>>({});
  const [notes, setNotes] = useState("");
  // Money boxes a person typed 0 in: an empty one takes the register's
  // figure, a 0 is theirs and stays (owner, 2026-12-24).
  const [zeros, setZeros] = useState(NO_ZEROS);
  // The same buffer as it is this very moment, for a save.
  const typed = useRef({
    money: {} as Record<string, number>,
    counts: {} as Record<string, string>,
    zeros: NO_ZEROS,
    notes: "",
  });
  const inTurn = useInTurn();
  const [busy, setBusy] = useState(false);
  const [pulling, setPulling] = useState(false);
  // The page's own pull of the register's numbers failed: said in the
  // register strip, never as a toast (nobody pressed anything).
  const [pullFailed, setPullFailed] = useState(false);
  const [confirmLock, setConfirmLock] = useState(false);
  const [savedAt, setSavedAt] = useState<Date | null>(null);
  // The last save failed: the toolbar says "Not saved" instead of
  // "Saved", and the boxes it held go again with the next save.
  const [saveFailed, setSaveFailed] = useState(false);
  // Taxable / Non tax as the departments add up: shown on a button,
  // never put in the boxes (owner, 2026-12-15).
  const [showDeptSums, setShowDeptSums] = useState(false);

  // Boxes typed in and not saved yet, each with how many times it
  // was typed in. A fresh answer from the server (a save of another
  // box, the register's numbers, a restore) fills every box EXCEPT
  // these, so it never wipes what is being typed.
  const dirty = useRef(new Map<string, number>());
  // Boxes whose save never reached the server and that are still
  // unsaved: sent again with the next save, whichever box that is for.
  const failed = useRef(new Set<string>());
  // Boxes the server said no to: sent again only with their own row,
  // so one bad figure never keeps the others from saving.
  const refused = useRef(new Set<string>());
  const hydratedFor = useRef<string | null>(null);
  // The day on screen: a save can end after the person moved on, and
  // the boxes are then the other day's.
  const shown = useRef(day);
  // Counts the days opened: back on the same day is another visit, and
  // a save still waiting from the one before is not this one's.
  const visit = useRef(0);
  useEffect(() => { shown.current = day; visit.current += 1; }, [day]);

  function touch(key: string) {
    dirty.current.set(key, (dirty.current.get(key) ?? 0) + 1);
  }
  function typeMoney(key: string, dollars: number) {
    touch(key);
    typed.current.money = { ...typed.current.money, [key]: dollars };
    setMoney(typed.current.money);
  }
  /** Said with every change of a money box, before its figure. */
  function typeZero(key: string, isZero: boolean) {
    if (typed.current.zeros.has(key) === isZero) return;
    const next = new Set(typed.current.zeros);
    if (isZero) next.add(key);
    else next.delete(key);
    typed.current.zeros = next;
    setZeros(next);
  }
  function typeCount(key: string, text: string) {
    touch(key);
    typed.current.counts = { ...typed.current.counts, [key]: text };
    setCounts(typed.current.counts);
  }
  function typeNotes(text: string) {
    touch(NOTES_KEY);
    typed.current.notes = text;
    setNotes(text);
  }
  /** Boxes the server does not have although a save was tried. */
  const unsaved = () => [...failed.current, ...refused.current].filter(
    (k) => dirty.current.has(k));

  useEffect(() => {
    if (!data) return;
    const sheet = `${data.store_id}:${data.entry_date}`;
    const fresh = hydratedFor.current !== sheet;
    if (fresh) {
      hydratedFor.current = sheet;
      dirty.current.clear();
      failed.current.clear();
      refused.current.clear();
    }
    const typing = dirty.current;
    // Hydrate the edit buffer from the fetched day, keeping the boxes
    // being typed in.
    const was = typed.current;
    typed.current = {
      money: Object.fromEntries(Object.entries(data.values).map(([k, v]) => [
        k, typing.has(k) ? was.money[k] ?? 0 : centsToDollars(v)])),
      counts: Object.fromEntries(Object.entries(data.counts).map(([k, v]) => [
        k, typing.has(k) ? was.counts[k] ?? ""
          : v || data.typed_zeros.includes(k) ? String(v) : ""])),
      zeros: new Set([
        ...data.typed_zeros.filter((k) => !typing.has(k)),
        ...[...was.zeros].filter((k) => typing.has(k)),
      ]),
      notes: typing.has(NOTES_KEY) ? was.notes : data.notes || "",
    };
     
    setMoney(typed.current.money);
    setCounts(typed.current.counts);
    setZeros(typed.current.zeros);
    setNotes(typed.current.notes);
    if (fresh) {
      setSavedAt(null);
      setSaveFailed(false);
      setPullFailed(false);
    }
  }, [data]);

  // Totals recomputed from the buffer so the header tracks typing
  // rather than the last save. Column membership comes from the
  // server-supplied layout, so this can't disagree with the API.
  const totals = useMemo(() => {
    const columns: Record<string, number> = { sales: 0, tenders: 0, deposit: 0 };
    for (const column of data?.layout ?? []) {
      for (const section of column.sections) {
        for (const f of section.fields) {
          // Refunds, discounts, coupons: shown, already off the sales.
          if (f.in_total === false) continue;
          columns[column.column] = (columns[column.column] ?? 0)
            + dollarsToCents(money[f.key] ?? 0);
        }
      }
    }
    const overShort = columns.tenders - columns.sales;
    // The cash that would make the day balance: what a person counted,
    // less the over / short on screen, the lottery's with it. Never
    // written into the box: Closing cash is what was counted (owner,
    // 2026-12-15).
    const expectedClosing = dollarsToCents(money[CLOSING_CASH] ?? 0)
      - overShort - (data?.lottery_over_short_cents ?? 0);
    return { columns, overShort, expectedClosing };
  }, [data, money]);

  const locked = data?.is_locked ?? false;
  const canEdit = canDo("day_close.update");
  const readOnly = locked || !canEdit;
  const register = data?.register_day ?? null;
  // A day the register sent but could not fill (a department not set
  // up), or whose numbers are not on the sheet yet, has no figures to
  // show: "Register $0.00" would be untrue.
  const registerLines = useMemo(
    () => new Set(
      register && !register.problem && !register.pending ? register.lines : []),
    [register],
  );
  const deptSplit: Record<string, number> = register?.department_split ?? {};
  // The Lottery day sheet's over / short joins this one (owner 8j).
  const lotteryOverShort = data?.lottery_over_short_cents ?? null;
  const hasDeptSums = Object.keys(deptSplit).length > 0;
  const brandsByLine = useMemo(() => {
    const out: Record<string, StoreBookCardBrandList> = {};
    for (const b of register?.card_brands ?? []) out[b.line] = b;
    return out;
  }, [register]);
  const chevronCents = register?.chevron_rewards_cents ?? 0;

  function store(next: StoreBookSheet) {
    qc.setQueryData(
      ["storebook", "day", next.store_id, next.entry_date], next,
    );
    void qc.invalidateQueries({ queryKey: ["storebook", "month"] });
    void qc.invalidateQueries({ queryKey: ["retail-pl"] });
    // The day after shows this one's closing cash.
    void qc.invalidateQueries({
      queryKey: ["storebook", "day"],
      predicate: (q) => q.queryKey[3] !== next.entry_date,
    });
  }

  /** The boxes in `keys` as they read now. */
  function boxesNow(keys: string[]): SentBox[] {
    const { money: m, counts: c, notes: n, zeros: z } = typed.current;
    const rowOf = new Map<string, string>();
    for (const column of data?.layout ?? []) {
      for (const section of column.sections) {
        for (const f of section.fields) {
          if (f.gallons_field) rowOf.set(f.gallons_field, f.key);
        }
      }
    }
    return keys.map((key) => {
      const box = { key, row: rowOf.get(key) ?? key, stamp: dirty.current.get(key) };
      if (key === NOTES_KEY) return { ...box, kind: "notes", value: n };
      return data && Object.hasOwn(data.counts, key)
        ? { ...box, kind: "count", value: c[key] ? Number(c[key]) || 0 : null }
        : {
          ...box, kind: "money",
          value: m[key] || z.has(key) ? dollarsToCents(m[key] ?? 0) : null,
        };
    });
  }

  /** Save the boxes in `keys` if any of them was typed in, with every
   *  box whose earlier save failed and is still unsaved. True when
   *  nothing of it is left unsaved. */
  async function save(keys: string[]): Promise<boolean> {
    if (readOnly) return true;
    if (!keys.some((k) => dirty.current.has(k))) return true;
    const boxes = boxesNow([...new Set([
      ...keys,
      ...[...failed.current].filter((k) => dirty.current.has(k)),
    ])]);
    const asked = visit.current;
    return inTurn(() => send(boxes, asked));
  }

  async function send(boxes: SentBox[], asked: number): Promise<boolean> {
    // The save before this one took them along: nothing left to send.
    if (visit.current === asked && !boxes.some((b) => dirty.current.has(b.key))) return true;
    try {
      const next = await updateStoreBookDay(day, bodyOf(boxes));
      if (shown.current !== day) {
        store(next);
        return true;
      }
      // Typed in again while the save was on its way: still unsaved.
      for (const { key, stamp } of boxes) {
        failed.current.delete(key);
        refused.current.delete(key);
        if (dirty.current.get(key) === stamp) dirty.current.delete(key);
      }
      store(next);
      // "Saved" only once nothing waits any more.
      const waiting = unsaved().length > 0;
      setSaveFailed(waiting);
      setSavedAt(waiting ? null : new Date());
      return true;
    } catch (err) {
      const said = isRefusal(err);
      const lockedMeanwhile = err instanceof ApiError && err.status === 409;
      // One bad figure among them: each row goes on its own, so it
      // holds back no other.
      const rows = [...new Set(boxes.map((b) => b.row))];
      if (said && !lockedMeanwhile && rows.length > 1) {
        let done = true;
        for (const row of rows) {
          done = await send(boxes.filter((b) => b.row === row), asked) && done;
        }
        return done;
      }
      if (shown.current !== day) {
        // Another day is on the page: say which one was not saved.
        toast({
          message: t("fuel.dayNotSaved", {
            day: formatDayLabel(day), reason: apiErrorMessage(err, t("sbDay.saveFailed")),
          }),
          tone: "error",
        });
        return false;
      }
      for (const { key } of boxes) {
        failed.current.delete(key);
        refused.current.delete(key);
        // Somebody locked the day: it shows what it was locked with.
        if (lockedMeanwhile) dirty.current.delete(key);
        else (said ? refused : failed).current.add(key);
      }
      if (lockedMeanwhile) void refetch();
      // Never "Saved" over a number the server does not have.
      setSavedAt(null);
      setSaveFailed(unsaved().length > 0);
      toastApiError(err, t("sbDay.saveFailed"));
      return false;
    }
  }

  /** Opening balance = the closing cash counted on the sheet before,
   *  when the person says so: never filled by itself. */
  function takePreviousClosing(cents: number) {
    typeMoney(OPENING_BALANCE, centsToDollars(cents));
    void save([OPENING_BALANCE]);
  }

  function saveRow(f: StoreBookField) {
    void save(f.gallons_field ? [f.key, f.gallons_field] : [f.key]);
  }

  /** Take the register's day close onto the sheet. `quiet` is the
   *  page doing it by itself as a day opens: no toast either way. */
  async function pullRegister(quiet: boolean) {
    setPulling(true);
    try {
      store(await inTurn(() => pullStoreBookRegister(day)));
      if (shown.current === day) setPullFailed(false);
      if (!quiet) toast({ message: t("sbDay.reg.taken"), tone: "success" });
    } catch (err) {
      // The page's own try says so in the strip, with no toast: a
      // person who never pressed anything still learns the numbers
      // are not there, and that Refresh tries again.
      if (quiet) {
        if (shown.current === day) setPullFailed(true);
      } else toastApiError(err, t("sbDay.reg.failed"));
    } finally {
      setPulling(false);
    }
  }

  // Opening a day takes the register's numbers when it holds some
  // the sheet has not taken: once per day and per arrival, so a
  // refusal (a read-only session) is never retried in a loop.
  const autoPulled = useRef<string | null>(null);
  const pendingKey = data && register?.pending && !locked && canEdit
    ? `${data.store_id}:${data.entry_date}:${register.received_at ?? ""}`
    : null;
  useEffect(() => {
    if (pendingKey == null || autoPulled.current === pendingKey) return;
    autoPulled.current = pendingKey;
    void pullRegister(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on the day and the arrival; pullRegister reads `day`, which the key already holds
  }, [pendingKey]);

  async function onRefreshRegister() {
    if (register?.ready && !readOnly) {
      await pullRegister(false);
    } else {
      setPulling(true);
      try {
        await refetch();
      } finally {
        setPulling(false);
      }
    }
  }

  /** The register's money for a line the store had switched off: on
   *  again, and taken by this day. */
  async function onSwitchOn(item: StoreBookRegisterItem) {
    setPulling(true);
    try {
      const lines = await updateStoreBookLine(item.code, { hidden: false });
      qc.setQueriesData({ queryKey: ["storebook", "lines"] }, lines);
      await pullRegister(false);
      void qc.invalidateQueries({ queryKey: ["storebook"] });
    } catch (err) {
      toastApiError(err, t("sbLines.saveFailed"));
    } finally {
      setPulling(false);
    }
  }

  async function onToggleLock() {
    setBusy(true);
    try {
      // A lock closes the day as it is on the server: what is typed
      // goes first, and a day that cannot save it is not locked.
      if (!locked && !await save([...dirty.current.keys()])) return;
      const next = await inTurn(() => setStoreBookLock(day, !locked));
      store(next);
      // The Lottery day sheet is view only on a locked day too.
      void qc.invalidateQueries({ queryKey: ["lottery", "sheet"] });
      toast({
        message: next.is_locked ? t("sbDay.locked") : t("sbDay.unlocked"),
        tone: "success",
      });
    } catch (err) {
      toastApiError(err, t("sbDay.lockFailed"));
    } finally {
      setBusy(false);
      setConfirmLock(false);
    }
  }

  async function onRestore(fieldKey: string) {
    setBusy(true);
    const stamp = dirty.current.get(fieldKey);
    try {
      const next = await inTurn(() => restoreStoreBookField(day, fieldKey));
      // The register's number is what the box should now show, whatever
      // was typed in it before.
      if (shown.current === day && dirty.current.get(fieldKey) === stamp) {
        dirty.current.delete(fieldKey);
        failed.current.delete(fieldKey);
        refused.current.delete(fieldKey);
        setSaveFailed(unsaved().length > 0);
      }
      store(next);
      toast({ message: t("sbDay.restored"), tone: "success" });
    } catch (err) {
      toastApiError(err, t("sbDay.restoreFailed"));
    } finally {
      setBusy(false);
    }
  }

  // Figures the server does not have are lost with the page: asked
  // first, whichever way the person leaves.
  const guard = useUnsavedGuard(saveFailed);
  async function goToDay(next: string) {
    const go = () => {
      for (const k of unsaved()) dirty.current.delete(k);
      setSaveFailed(false);
      const params = new URLSearchParams(sp);
      params.set("date", next);
      setSP(params, { replace: true });
    };
    // One more try before asking.
    const waiting = unsaved();
    if (waiting.length === 0 || await save(waiting)) go();
    else guard.confirmLeave(go);
  }

  // Lines where the register's figure and the box disagree.
  const changed = data
    ? Object.entries(data.originals).filter(
      ([k, cents]) => cents !== dollarsToCents(money[k] ?? 0),
    ).length
    : 0;

  return (
    <PageShell gap="1rem">
      {/* Sticky: crumbs · day stepper · over/short + lock. It stays
          on screen while a day loads, so stepping through days never
          takes the arrows from under the cursor. */}
      <DayToolbar
        lead={<PageCrumbs current={formatDayLabel(day)} />}
        trail={
          <>
            <OverShortReadout
              label={t("sbDay.overShort")}
              tip={lotteryOverShort == null
                ? t("sbDay.overShortTip")
                : t("sbDay.overShortTipLottery", { amount: fmtMoney2(lotteryOverShort / 100) })}
              value={(totals.overShort + (lotteryOverShort ?? 0)) / 100}
              negative={totals.overShort + (lotteryOverShort ?? 0) < 0}
              // The figure and its colour are the calendar's, whatever is
              // still missing (owner, 2026-12-24); the note says why.
              note={totals.overShort !== 0 && !money[CLOSING_CASH]
                ? t("sbDay.overShortPending") : undefined}
            />
            {locked ? (
              <Pill tone="warning" dot>
                {t("daily.lockedAt", { at: formatDateTime(data?.locked_at) })}
              </Pill>
            ) : saveFailed ? (
              <Pill tone="warning" dot>{t("sbDay.notSaved")}</Pill>
            ) : savedAt ? (
              <Pill tone="accent">
                {t("daily.savedAt", { time: formatTime(savedAt) })}
              </Pill>
            ) : null}
            {/* Locking needs Edit on this book AND the "Lock / unlock
                days" switch, like the server's lock route. */}
            {data && canDo("day_lock.update") && (
              <LockButton
                locked={locked} busy={busy} perm="day_close.update"
                lockLabel={t("sbDay.lockDay")} unlockLabel={t("sbDay.unlock")}
                onToggle={() => {
                  if (locked) void onToggleLock();
                  else setConfirmLock(true);
                }}
              />
            )}
          </>
        }
      >
        <PeriodStepper
          unit="day"
          variant="chevrons"
          arrowKeys
          onPrev={() => { void goToDay(addDaysIso(day, -1)); }}
          onNext={() => { void goToDay(addDaysIso(day, 1)); }}
          // Back to the month of the day on screen, not today's.
          onCalendar={() => navigate(
            `/store-book?year=${Number(day.slice(0, 4))}&month=${Number(day.slice(5, 7))}`,
          )}
        >
          <DayStepLabel>{formatDayLabel(day)}</DayStepLabel>
        </PeriodStepper>
      </DayToolbar>

      {isLoading && <PageSkeleton header={false} />}
      {!isLoading && (isError || !data) && (
        <ErrorState
          message={t("sbDay.loadFailed")}
          onRetry={() => { void refetch(); }}
        />
      )}

      {data && (
        <>
          {locked && (
            <Alert tone="info">
              {canEdit && canDo("day_lock.update")
                ? t("sbDay.lockedCanUnlock")
                : t("sbDay.lockedAskAdmin")}
            </Alert>
          )}

          {register && (
            <RegisterStrip
              register={register}
              changed={changed}
              locked={locked}
              canEdit={canEdit}
              busy={pulling}
              pullFailed={pullFailed}
              onRefresh={() => { void onRefreshRegister(); }}
              onSwitchOn={(item) => { void onSwitchOn(item); }}
            />
          )}

          <div className={styles.columns}>
            {data.layout.map((column) => (
              <div key={column.column} className={styles.column}>
                <ColumnHeader
                  label={storeBookLabel(column.column, column.label, "column")}
                  value={(totals.columns[column.column] ?? 0) / 100}
                  tone={COLUMN_TONE[column.column] ?? "neutral"}
                  sub={column.column === "hidden"
                    ? t("sbDay.notInCashCount") : undefined}
                />
                {/* One card per column: a ledger, not a wall of boxes.
                    A group's heading is left out when it would only
                    repeat the name of its one line, and the store's
                    own lines have none: they read on from the lines
                    above them (owner, 2026-12-24). */}
                <Card className={styles.sheet} padding="0.2rem 0.9rem">
                  {column.sections.map((section, i) => {
                    const title = storeBookLabel(section.key, section.label);
                    const own = section.key === OWN_SECTION;
                    const bare = own || headingRepeats(section);
                    const above = column.sections[i - 1];
                    // No rule between the two, unless the lines above
                    // stand under a heading that is not theirs too.
                    const readsOn = own && above != null
                      && (headingRepeats(above) || above.key === PAID_OUT_SECTION);
                    const titleId = `${groupIdBase}-${section.key}`;
                    return (
                      <div
                        key={section.key}
                        className={`${styles.group}${readsOn ? ` ${styles.readsOn}` : ""}`}
                        // A group of one line that carries the same
                        // name needs no second announcement.
                        role={bare ? undefined : "group"}
                        aria-labelledby={bare ? undefined : titleId}
                      >
                        {!bare && (
                          <div className={styles.groupHead}>
                            <div id={titleId} className={styles.groupTitle}>
                              {title}
                            </div>
                            {section.key === SALES_SECTION && hasDeptSums && (
                              <button
                                type="button"
                                className={styles.groupAction}
                                aria-pressed={showDeptSums}
                                onClick={() => setShowDeptSums((v) => !v)}
                              >
                                {t(showDeptSums ? "sbDay.deptSumsHide" : "sbDay.deptSumsShow")}
                              </button>
                            )}
                          </div>
                        )}
                        {section.fields.map((f) => (
                          <BookRow
                            key={f.key}
                            field={f}
                            // A worked-out line (a formula, a carried
                            // figure) is never typed.
                            readOnly={readOnly || isWorked(f)}
                            value={money[f.key] ?? 0}
                            gallonsValue={
                              f.gallons_field
                                ? counts[f.gallons_field] ?? "" : ""
                            }
                            original={data.originals[f.key]}
                            fed={registerLines.has(f.key)}
                            expected={
                              f.key === CLOSING_CASH
                                ? totals.expectedClosing : undefined
                            }
                            previous={
                              f.key === OPENING_BALANCE
                                ? data.previous_closing ?? undefined : undefined
                            }
                            onUsePrevious={takePreviousClosing}
                            deptSum={
                              showDeptSums ? deptSplit[f.key] : undefined
                            }
                            onMoney={(v) => typeMoney(f.key, v)}
                            zeroTyped={zeros.has(f.key)}
                            // Only where the register has a figure an
                            // empty box would take.
                            onZeroTyped={
                              register?.lines.includes(f.key)
                                || data.originals[f.key] != null
                                ? (z) => typeZero(f.key, z) : undefined
                            }
                            onCompanion={typeCount}
                            onCommit={() => saveRow(f)}
                            onRestore={() => { void onRestore(f.key); }}
                            brands={brandsByLine[f.key]}
                          />
                        ))}
                      </div>
                    );
                  })}
                  {column.column === "tenders" && chevronCents !== 0 && (
                    <ChevronRewardsRow cents={chevronCents} />
                  )}
                  {!locked && (column.column === "sales" || column.column === "tenders") && (
                    <StoreBookLines side={column.column} />
                  )}
                </Card>
              </div>
            ))}
          </div>

          <Card>
            <Field label={t("sbDay.notes")}>
              <Textarea
                rows={3}
                maxLength={NOTES_MAX}
                value={notes}
                disabled={readOnly}
                onChange={(e) => typeNotes(e.target.value)}
                onBlur={() => { void save([NOTES_KEY]); }}
              />
            </Field>
          </Card>
        </>
      )}

      <ConfirmDialog
        open={confirmLock}
        title={t("sbDay.lockTitle")}
        message={t("sbDay.lockMessage")}
        confirmLabel={t("sbDay.lockDay")}
        busy={busy}
        onConfirm={() => { void onToggleLock(); }}
        onCancel={() => setConfirmLock(false)}
      />
      <ConfirmDialog {...guard.dialogProps} />
    </PageShell>
  );
}


/** A group of one line whose name is the group's name. */
function headingRepeats(section: StoreBookSheet["layout"][number]["sections"][number]) {
  const only = section.fields.length === 1 ? section.fields[0] : null;
  return only != null
    && storeBookLabel(only.key, only.label) === storeBookLabel(section.key, section.label);
}


/** One line of the sheet: its name on the left, the money box (with
 *  the gallons box beside fuel) on the right, and under them the
 *  register's figure when the register reported one. */
function BookRow({
  field, readOnly, value, gallonsValue, original, fed, expected, previous,
  onUsePrevious, deptSum, onMoney, zeroTyped, onZeroTyped, onCompanion, onCommit, onRestore, brands,
}: {
  field: StoreBookField;
  readOnly: boolean;
  value: number;
  gallonsValue: string;
  /** Cents the register reported; undefined on a hand-typed line. */
  original?: number;
  /** The register fills this line: its figure shows, 0.00 when it
   *  sent nothing. */
  fed: boolean;
  /** Cents the day needs here to balance (Closing cash only): shown
   *  under the box, never put in it. */
  expected?: number;
  /** The closing cash counted on the sheet before (Opening balance
   *  only), with a button that puts it in the box. */
  previous?: { entry_date: string; cents: number };
  onUsePrevious: (cents: number) => void;
  /** Cents the merchandise departments add up to on this line
   *  (Taxable / Non tax), shown while the person asked for it. */
  deptSum?: number;
  onMoney: (v: number) => void;
  /** A 0 a person typed stands in the box (it is not empty). */
  zeroTyped: boolean;
  onZeroTyped?: (typed: boolean) => void;
  onCompanion: (key: string, v: string) => void;
  onCommit: () => void;
  onRestore: () => void;
  /** Cards / Gas POS cards: the day's card brands, read only. */
  brands?: StoreBookCardBrandList;
}) {
  const t = useT();
  const captionId = useId();
  const label = storeBookLabel(field.key, field.label);
  const cents = dollarsToCents(value);
  // A line the register fills always shows its figure (0.00 when it
  // sent nothing); a line it never fills shows nothing, unless a day
  // still holds a figure from before the line was moved.
  const hasRegister = fed || original != null;
  const registerCents = original ?? 0;
  const differs = hasRegister && registerCents !== cents;
  const amount = fmtMoney2(registerCents / 100);

  return (
    <div className={styles.row}>
      <span className={styles.rowLabel}>
        {label}
        {field.in_total === false && (
          <span className={styles.rowNote}>{t("sbDay.notInTotal")}</span>
        )}
        {field.worked && (
          <span className={styles.rowNote}>{t("sbDay.worked")}</span>
        )}
      </span>
      <div
        className={styles.rowInputs}
        onBlur={(e) => {
          // Moving between the gallons box and the money box of the
          // same line is not leaving the line.
          if (!e.currentTarget.contains(e.relatedTarget)) onCommit();
        }}
      >
        {/* The kit input is as wide as its box, so each companion
            gets a box of its own width. */}
        {field.gallons_field && (
          <div className={styles.gallonsBox}>
            <Input
              type="number" step="0.001" inputMode="decimal"
              aria-label={t("sbDay.gallons")}
              value={gallonsValue}
              disabled={readOnly}
              onChange={(e) => onCompanion(field.gallons_field!, e.target.value)}
            />
            <span className={styles.gallonsUnit} aria-hidden="true">
              {t("sbDay.gal")}
            </span>
          </div>
        )}
        <div className={styles.moneyBox}>
          <MoneyInput
            aria-label={label}
            aria-describedby={
              hasRegister || expected != null || previous != null
                ? captionId : undefined
            }
            value={value}
            onChange={onMoney}
            zeroTyped={zeroTyped}
            onZeroTyped={onZeroTyped}
            // A refund day's sale, a coupon line: the minus stays.
            allowNegative
            disabled={readOnly}
            fullWidth
            dense
          />
        </div>
      </div>
      {hasRegister && (
        <RegisterFigure
          id={captionId}
          className={styles.reg}
          value={amount}
          differs={differs}
          // "Use" takes back a figure the register sent; with none
          // there is nothing to take.
          onUse={readOnly || original == null ? undefined : onRestore}
        />
      )}
      {deptSum != null && (
        <RegisterFigure
          className={styles.reg}
          value={fmtMoney2(deptSum / 100)}
          text={t("sbDay.deptSum", { amount: fmtMoney2(deptSum / 100) })}
          differs={deptSum !== cents}
        />
      )}
      {!hasRegister && expected != null && (
        <RegisterFigure
          id={captionId}
          className={styles.reg}
          value={fmtMoney2(expected / 100)}
          text={t("sbDay.expectedCash", { amount: fmtMoney2(expected / 100) })}
          differs={expected !== cents}
          empty={cents === 0 && expected !== 0}
        />
      )}
      {!hasRegister && previous != null && (
        <RegisterFigure
          id={captionId}
          className={styles.reg}
          value={fmtMoney2(previous.cents / 100)}
          text={t("sbDay.previousClosing", {
            day: formatDayLabel(previous.entry_date),
            amount: fmtMoney2(previous.cents / 100),
          })}
          differs={previous.cents !== cents}
          empty={cents === 0 && previous.cents !== 0}
          useTitle={t("sbDay.previousClosingUse")}
          onUse={readOnly ? undefined : () => onUsePrevious(previous.cents)}
        />
      )}
      {brands && brands.rows.length > 0 && (
        <div className={styles.brands}>
          <CardBrands brands={brands} />
        </div>
      )}
    </div>
  );
}


/** A card line's brands (owner, 2026-12-16, P5): what the day's
 *  transactions took on each, with how many payments, and the
 *  difference from the register's figure for the line when there is
 *  one. Read only: it never changes the box or a total. */
function CardBrands({ brands }: { brands: StoreBookCardBrandList }) {
  const t = useT();
  const name = (b: StoreBookCardBrand) => {
    if (b.group === "debit") return t("sbDay.brands.debit");
    if (b.group === "gift") return t("sbDay.brands.gift");
    if (b.group === "unknown") return t("sbDay.brands.unknown");
    if (b.group === "fleet") return t("sbDay.brands.fleet", { name: b.name });
    return b.name;
  };
  const difference = brands.difference_cents;
  return (
    <Disclosure
      prominent
      summary={t("sbDay.brands.show")}
      summaryOpen={t("sbDay.brands.hide")}
    >
      <InfoList>
        {brands.rows.map((b) => (
          <InfoRow
            key={`${b.group}:${b.name}`}
            label={tn("sbDay.brands.row", b.count, fmtNumber, { name: name(b) })}
            value={fmtMoney2(b.amount_cents / 100)}
            money
          />
        ))}
        <InfoRow
          label={t("sbDay.brands.total")}
          value={fmtMoney2(brands.total_cents / 100)}
          money
        />
        {difference != null && difference !== 0 && (
          <InfoRow
            label={t("sbDay.brands.difference", {
              register: fmtMoney2((brands.register_cents ?? 0) / 100),
            })}
            value={fmtMoney2(difference / 100)}
            emphasis
          />
        )}
      </InfoList>
      <p className={styles.brandsNote}>{t("sbDay.brands.note")}</p>
    </Disclosure>
  );
}


/** What Chevron owes back for its Rewards fuel discount on this day
 *  (owner, 2026-12-16, P8): shown at the end of Out, never added into
 *  a total, connected to nothing until the owner says how it is paid. */
function ChevronRewardsRow({ cents }: { cents: number }) {
  const t = useT();
  return (
    <div className={styles.group}>
      <div className={styles.row}>
        <span className={styles.rowLabel}>
          {t("sbDay.chevron.label")}
          <InfoTip text={t("sbDay.chevron.tip")} />
          <span className={styles.rowNote}>{t("sbDay.chevron.note")}</span>
        </span>
        <span className={styles.infoValue}>{fmtMoney2(cents / 100)}</span>
      </div>
    </div>
  );
}


/** What the register's day close says about this day: the period it
 *  covers, how many lines a person changed, and anything it reported
 *  that the sheet could not place. */
function RegisterStrip({
  register, changed, locked, canEdit, busy, pullFailed, onRefresh, onSwitchOn,
}: {
  register: StoreBookRegisterDay;
  changed: number;
  locked: boolean;
  canEdit: boolean;
  busy: boolean;
  /** The page's own pull as the day opened failed. */
  pullFailed: boolean;
  onRefresh: () => void;
  onSwitchOn: (item: StoreBookRegisterItem) => void;
}) {
  const t = useT();

  if (register.problem === "shifts") {
    return (
      <div className={styles.register}>
        <RegisterIcon />
        <p className={`${styles.registerNote} ${styles.registerWarn}`}>
          {t("sbDay.reg.shifts")}
        </p>
      </div>
    );
  }
  if (!register.has_data) {
    return (
      <div className={`${styles.register} ${styles.registerQuiet}`}>
        <RegisterIcon />
        <span className={styles.registerMeta}>{t("sbDay.reg.none")}</span>
      </div>
    );
  }

  const period = register.period_start && register.period_end
    ? t("sbDay.reg.period", {
      from: formatDateTime(register.period_start),
      to: formatDateTime(register.period_end),
    })
    : "";
  const itemName = (i: StoreBookRegisterItem) => (
    i.kind === "payment_type"
      ? t("sbDay.reg.paymentType", { code: i.code })
      : i.kind === "line"
        ? t("sbDay.reg.lineOff", { name: storeBookLabel(i.code, i.name) })
        : [i.code, i.name].filter(Boolean).join(" · ")
  );

  return (
    <div className={styles.register}>
      <RegisterIcon />
      <div className={styles.registerText}>
        <span className={styles.registerTitle}>{t("sbDay.reg.title")}</span>
        {period && <span className={styles.registerMeta}>{period}</span>}
      </div>
      <div className={styles.registerTrail}>
        {register.ready && !register.pending && (
          changed === 0
            ? <Pill tone="accent" dot>{t("sbDay.reg.allMatch")}</Pill>
            : (
              <Pill tone="warning" dot>
                {t("sbDay.reg.changed", { count: changed })}
              </Pill>
            )
        )}
        <Button
          tone="secondary" size="sm" busy={busy}
          title={t("sbDay.reg.refreshTitle")}
          onClick={onRefresh}
        >
          {t("sbDay.reg.refresh")}
        </Button>
      </div>

      {pullFailed && register.pending && (
        <p className={`${styles.registerNote} ${styles.registerWarn}`} role="status">
          {t("sbDay.reg.pullFailed")}
        </p>
      )}
      {register.sales_check && (
        <SalesCheck check={register.sales_check} />
      )}
      {register.problem === "waiting" && (
        <p className={styles.registerNote}>{t("sbDay.reg.waiting")}</p>
      )}
      {register.period_count > 1 && (
        // A skipped close, then two closes filed under one day: the
        // books add them together (owner, 2026-12-15).
        <p className={`${styles.registerNote} ${styles.registerWarn}`}>
          {t("sbDay.reg.twoCloses", { count: register.period_count })}
        </p>
      )}
      {register.problem === "departments" && (
        <div className={`${styles.registerNote} ${styles.registerWarn}`}>
          <span>{t("sbDay.reg.departments")}</span>
          <ItemList items={register.unmapped} name={itemName} />
          <ButtonLink to="/account/departments" tone="secondary" size="sm">
            {t("sbDay.reg.departmentsLink")}
          </ButtonLink>
        </div>
      )}
      {register.problem === "tax_split" && (
        <div className={`${styles.registerNote} ${styles.registerWarn}`}>
          <span>{t("sbDay.reg.taxSplit")}</span>
          <ButtonLink to="/account/departments" tone="secondary" size="sm">
            {t("sbDay.reg.departmentsLink")}
          </ButtonLink>
          {/* Where a department goes is the other half of this. */}
          <ButtonLink to="/account/chart-of-accounts" tone="secondary" size="sm">
            {navWord("Chart of accounts")}
          </ButtonLink>
        </div>
      )}
      {register.pending && (locked || !canEdit) && (
        <p className={`${styles.registerNote} ${styles.registerWarn}`}>
          {locked ? t("sbDay.reg.pendingLocked") : t("sbDay.reg.pendingView")}
        </p>
      )}
      {register.ready && register.unplaced.length > 0 && (
        <div className={styles.registerNote}>
          <span>{t("sbDay.reg.unplaced")}</span>
          <ItemList items={register.unplaced} name={itemName} />
          {/* A department is put on a line on the Chart of accounts'
              Departments tab, a payment type number on its Payment
              types tab: each link opens the tab that places it. A
              switched-off line is switched on right here. */}
          {canDo("chart_of_accounts.update") && !locked && register.unplaced
            .filter((item) => item.kind === "line").map((item) => (
              <Button
                key={item.code} tone="secondary" size="sm"
                onClick={() => onSwitchOn(item)}
              >
                {t("sbDay.reg.switchOn", { name: storeBookLabel(item.code, item.name) })}
              </Button>
            ))}
          {register.unplaced.some((item) => item.kind === "department") && (
            <ButtonLink to="/account/chart-of-accounts" tone="secondary" size="sm">
              {navWord("Chart of accounts")}
            </ButtonLink>
          )}
          {register.unplaced.some((item) => item.kind === "payment_type") && (
            <ButtonLink
              to="/account/chart-of-accounts?tab=payments" tone="secondary" size="sm"
            >
              {t("sbDay.reg.placePayments")}
            </ButtonLink>
          )}
        </div>
      )}
    </div>
  );
}

/** Do the day's transactions add up to the register's sales? (S4, the
 *  same comparison as the month calendar's ✓ / ✗.) */
function SalesCheck({
  check,
}: {
  check: NonNullable<StoreBookRegisterDay["sales_check"]>;
}) {
  const t = useT();
  const differs = check.transactions_cents !== check.register_cents;
  return (
    <div className={styles.registerNote}>
      <RegisterFigure
        className={styles.salesCheck}
        value=""
        differs={differs}
        text={t("sbDay.reg.salesCheck", {
          transactions: fmtMoney2(check.transactions_cents / 100),
          book: fmtMoney2(check.register_cents / 100),
          difference: fmtMoney2(
            Math.abs(check.transactions_cents - check.register_cents) / 100,
          ),
        })}
      />
    </div>
  );
}

function ItemList({
  items, name,
}: {
  items: StoreBookRegisterItem[];
  name: (i: StoreBookRegisterItem) => string;
}) {
  return (
    <ul className={styles.registerItems}>
      {items.map((i) => (
        <li key={`${i.kind}:${i.code}`}>
          <Pill>
            <span>{name(i)}</span>
            <span className={styles.registerAmount}>
              {fmtMoney2(i.amount_cents / 100)}
            </span>
          </Pill>
        </li>
      ))}
    </ul>
  );
}

// Inline stroke SVG (design system: stroke-width 2, round caps,
// currentColor, fill none).
function RegisterIcon() {
  return (
    <svg className={styles.registerIcon} width="18" height="18"
      viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="3" y="13" width="18" height="8" rx="1.5" />
      <path d="M7 13V5h10v8M10 8h4M11 17h2" />
    </svg>
  );
}
