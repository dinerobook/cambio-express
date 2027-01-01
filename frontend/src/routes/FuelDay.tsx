import { useEffect, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  readAgainWhenOpened, updateFuelDay, useFuelDay,
  type FuelDay as FuelDaySheet, type FuelDayLine, type FuelDayLineWrite,
  type FuelGrade,
} from "../api/fuel";
import {
  Alert, Button, ButtonLink, Card, ConfirmDialog, EmptyState, ErrorState, Field, InfoTip, Input,
  Loading, PageHeader, PageShell, PeriodStepper, Pill, Textarea, useToast,
} from "../components/ui";
import { DayStepLabel } from "../components/DayBookChrome";
import { FuelTabs } from "../components/FuelTabs";
import { PageCrumbs } from "../components/PageCrumbs";
import { RegisterFigure } from "../components/RegisterFigure";
import { canDo } from "../lib/access";
import { ApiError, apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { addDaysIso, formatDate, formatDayLabel, formatTime, todayIso } from "../lib/datetime";
import { fmtMoney2, fmtQuantity } from "../lib/formatters";
import { useInTurn } from "../lib/useInTurn";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";
import styles from "./FuelDay.module.css";

// /app/fuel?date=YYYY-MM-DD — the fuel book for one day.
//
// One row per grade. What the pumps sold comes from the register's
// fuel report; what the company delivered and the closing stick are
// typed. The server works out the rest (`api/Modules/Fuel/Services`):
//
//   opening    = the last stick, carried forward
//   books      = opening + delivered − sold − what the blends took
//   over/short = closing stick − books
//
// A blend (Plus) has no tank: it shows what it sold, and its gallons
// come out of the tanks it is mixed from. Like the daily book, a row
// is saved when the cursor leaves it.

type FieldKey =
  | "gallons_sold" | "amount_sold" | "delivered_gallons"
  | "closing_inches" | "closing_gallons";

const FIELDS: FieldKey[] = [
  "gallons_sold", "amount_sold", "delivered_gallons",
  "closing_inches", "closing_gallons",
];

const NOTES_KEY = "notes";

type Buffer = Record<string, Record<FieldKey, string>>;

function num(value: number | null | undefined): string {
  return value == null ? "" : String(value);
}

/** What each grade's boxes are kept under, and the grades last seen. */
type RowKeys = { grades: FuelGrade[]; of: ReadonlyMap<number, string> };

/** A grade keeps the key it was first seen with. The ready-made ones
 *  (ids below zero) get their real ids with the store's first save,
 *  while somebody may be typing in the next box: the grade of the same
 *  number and name then goes on under the same key. */
function nextRowKeys(was: RowKeys, grades: FuelGrade[]): RowKeys {
  const of = new Map(was.of);
  for (const g of grades) {
    if (of.has(g.id)) continue;
    const ready = was.grades.find((b) => (
      b.id < 0 && b.code === g.code && b.name === g.name
    ));
    of.set(g.id, (ready && of.get(ready.id)) ?? `grade ${g.id}`);
  }
  return { grades, of };
}

/** The boxes of a line as the server sent them: a sold box shows the
 *  register's figure until somebody types another. */
function boxesOf(line: FuelDayLine): Record<FieldKey, string> {
  const amount = line.amount_sold_cents ?? line.register_amount_cents;
  return {
    gallons_sold: num(line.gallons_sold ?? line.register_gallons),
    amount_sold: amount == null ? "" : (amount / 100).toFixed(2),
    // The day's invoices fill Delivered until somebody types another.
    delivered_gallons: num(line.delivered_gallons ?? line.invoice_gallons),
    closing_inches: num(line.closing_inches),
    closing_gallons: num(line.closing_gallons),
  };
}

function parse(value: string): number | null {
  const trimmed = value.trim();
  if (trimmed === "") return null;
  const n = Number(trimmed);
  return Number.isFinite(n) ? n : null;
}

export default function FuelDay() {
  const t = useT();
  const [sp, setSP] = useSearchParams();
  const day = sp.get("date") || todayIso();
  const qc = useQueryClient();
  const toast = useToast();
  const { data, isLoading, isError, error, refetch } = useFuelDay(day);
  const canEdit = canDo("fuel.update");

  const [rowKeys, setRowKeys] = useState<RowKeys>({ grades: [], of: new Map() });
  if (data && rowKeys.grades !== data.grades) {
    setRowKeys(nextRowKeys(rowKeys, data.grades));
  }
  const rowOf = (gradeId: number) => rowKeys.of.get(gradeId) ?? `grade ${gradeId}`;

  const [boxes, setBoxes] = useState<Buffer>({});
  const [notes, setNotes] = useState("");
  const [serverError, setServerError] = useState<string | null>(null);
  // The day on screen: a save can end after the person moved on.
  const shown = useRef(day);
  // Counts the days opened: back on the same day is another visit, and
  // a save still waiting from the one before is not this one's.
  const visit = useRef(0);
  useEffect(() => { shown.current = day; visit.current += 1; }, [day]);
  // Boxes going back to the register's figure whose save has not landed.
  const taking = useRef(new Set<string>());
  // What the last save of it refused: a grade's row, or the notes.
  // Shown until that very part is saved, whatever else saves meanwhile.
  const [failed, setFailed] = useState<ReadonlySet<string>>(new Set());
  const [savedAt, setSavedAt] = useState<Date | null>(null);
  // Boxes typed in and not saved yet (`row:field`), each with how
  // many times: a fresh answer from the server fills every other box.
  const dirty = useRef(new Map<string, number>());
  const hydratedFor = useRef<string | null>(null);

  useEffect(() => {
    if (!data) return;
    const fresh = hydratedFor.current !== data.day;
    if (fresh) {
      hydratedFor.current = data.day;
      dirty.current.clear();
      setSavedAt(null);
      setServerError(null);
      setFailed(new Set());
      taking.current.clear();
    }
    const typing = dirty.current;
    setBoxes((prev) => {
      const next: Buffer = {};
      for (const line of data.lines) {
        const sent = boxesOf(line);
        const row = rowKeys.of.get(line.grade_id) ?? `grade ${line.grade_id}`;
        const mine = prev[row];
        next[row] = Object.fromEntries(
          (Object.keys(sent) as FieldKey[]).map((k) => [
            k,
            typing.has(`${row}:${k}`) && mine ? mine[k] : sent[k],
          ]),
        ) as Record<FieldKey, string>;
      }
      return next;
    });
    if (!typing.has(NOTES_KEY)) setNotes(data.notes);
    // Typed on a grade that is not here any more (deleted, or a
    // ready-made one somebody else changed): not saved, and said so.
    const here = new Set(data.lines.map((line) => rowKeys.of.get(line.grade_id)));
    const gone = [...typing.keys()].filter((k) => k !== NOTES_KEY)
      .map((k) => k.slice(0, k.lastIndexOf(":"))).filter((row) => !here.has(row));
    if (gone.length > 0) {
      setServerError(t("fuel.server.gradesChanged"));
      setFailed((was) => new Set([...was, ...gone]));
    }
  }, [data, rowKeys, t]);

  const inTurn = useInTurn();
  // What the server does not have is lost with the page: asked first,
  // whichever way the person leaves.
  const guard = useUnsavedGuard(failed.size > 0);
  async function goToDay(next: string) {
    const go = () => {
      setFailed(new Set());
      const params = new URLSearchParams(sp);
      params.set("date", next);
      setSP(params, { replace: true });
    };
    // One more try before asking.
    if (failed.size === 0 || await saveAgain()) go();
    else guard.confirmLeave(go);
  }

  function setBox(row: string, key: FieldKey, value: string) {
    const k = `${row}:${key}`;
    taking.current.delete(k);
    dirty.current.set(k, (dirty.current.get(k) ?? 0) + 1);
    setBoxes((b) => ({ ...b, [row]: { ...b[row], [key]: value } }));
  }

  async function send(
    part: string, keys: string[],
    body: Parameters<typeof updateFuelDay>[1],
  ): Promise<boolean> {
    const sent = keys.map((k) => [k, dirty.current.get(k)] as const);
    const asked = visit.current;
    try {
      const next = await inTurn(async () => {
        // The save before this one took it along: nothing left to send.
        const left = visit.current !== asked
          || keys.some((k) => dirty.current.has(k) || taking.current.has(k));
        return left ? updateFuelDay(day, body) : null;
      });
      if (next == null) return true;
      const storeId = getCurrentIdentity()?.store_id;
      const here = shown.current === day;
      if (here) {
        for (const [k, stamp] of sent) {
          taking.current.delete(k);
          if (dirty.current.get(k) === stamp) dirty.current.delete(k);
        }
      }
      qc.setQueryData<FuelDaySheet>(["fuel", "day", storeId, next.day], next);
      // Other days open from this day's stick: fetch them afresh.
      void qc.invalidateQueries({
        queryKey: ["fuel", "day"],
        predicate: (q) => q.queryKey[3] !== next.day,
      });
      // A first figure can make the ready-made grades the store's own.
      void qc.invalidateQueries({ queryKey: ["fuel", "grades"] });
      void qc.invalidateQueries({ queryKey: ["retail-pl"] });
      if (!here) return true;
      setFailed((was) => {
        const left = new Set(was);
        left.delete(part);
        return left;
      });
      setSavedAt(new Date());
      return true;
    } catch (err) {
      readAgainWhenOpened(qc);
      const reason = apiErrorMessage(err, t("fuel.saveFailed"));
      if (shown.current !== day) {
        // The page already shows another day: say which one failed.
        toast({
          message: t("fuel.dayNotSaved", { day: formatDayLabel(day), reason }),
          tone: "error",
        });
        return false;
      }
      setServerError(reason);
      setFailed((was) => new Set(was).add(part));
      setSavedAt(null);
      return false;
    }
  }

  /** Save a grade's row: the boxes typed in and nothing else, so a
   *  figure shown in a box nobody touched is never stored as typed and
   *  what somebody else saved meanwhile stays. `take` goes back to the
   *  register's figure. */
  async function saveRow(
    line: FuelDayLine, take?: "gallons_sold" | "amount_sold",
  ): Promise<boolean> {
    if (!canEdit) return true;
    const row = rowOf(line.grade_id);
    const id = (k: FieldKey) => `${row}:${k}`;
    if (take) taking.current.add(id(take));
    // Still not saved from an earlier try: goes again with this one.
    const taken = FIELDS.filter((k) => taking.current.has(id(k)));
    const typed = FIELDS.filter((k) => dirty.current.has(id(k)) && !taken.includes(k));
    if (typed.length === 0 && taken.length === 0) return true;
    const box = boxes[row] ?? boxesOf(line);
    const write: FuelDayLineWrite = { grade_id: line.grade_id };
    for (const k of typed) {
      const value = parse(box[k]);
      if (k === "amount_sold") {
        write.amount_sold_cents = value == null ? null : Math.round(value * 100);
      } else {
        write[k] = value;
      }
    }
    if (taken.includes("gallons_sold")) write.gallons_sold = null;
    if (taken.includes("amount_sold")) write.amount_sold_cents = null;
    return send(row, [...typed, ...taken].map(id), { lines: [write] });
  }

  async function saveNotes(): Promise<boolean> {
    if (!canEdit || !dirty.current.has(NOTES_KEY)) return true;
    return send(NOTES_KEY, [NOTES_KEY], { notes });
  }

  async function saveAgain(): Promise<boolean> {
    const tries = (data?.lines ?? [])
      .filter((line) => failed.has(rowOf(line.grade_id))).map((line) => saveRow(line));
    if (failed.has(NOTES_KEY)) tries.push(saveNotes());
    // A row whose grade is gone has no save left to try: still not saved.
    const all = tries.length === failed.size;
    return (await Promise.all(tries)).every(Boolean) && all;
  }

  const grades = new Map<number, FuelGrade>(
    (data?.grades ?? []).map((g) => [g.id, g]),
  );
  const notFound = error instanceof ApiError && error.status === 404;

  return (
    <PageShell>
      <PageCrumbs back={false} current={formatDayLabel(day)} />
      {/* The day is picked in the header, so the Fuel tabs stay where
          they are on every tab. */}
      <PageHeader
        title={navWord("Fuel")} tip={t("fuel.tip")}
        actions={(
          <>
            {/* Never "Saved" beside a row that was not. */}
            {savedAt && failed.size === 0 && (
              <Pill tone="accent">{t("daily.savedAt", { time: formatTime(savedAt) })}</Pill>
            )}
            <PeriodStepper
              unit="day"
              variant="chevrons"
              arrowKeys
              onPrev={() => { void goToDay(addDaysIso(day, -1)); }}
              onNext={() => { void goToDay(addDaysIso(day, 1)); }}
              onToday={day === todayIso() ? undefined : () => { void goToDay(todayIso()); }}
            >
              <DayStepLabel>{formatDayLabel(day)}</DayStepLabel>
            </PeriodStepper>
          </>
        )}
      />
      <FuelTabs />

      {isLoading && <Loading />}
      {!isLoading && (isError || !data) && (
        // 404 = the fuel book is not switched on here: not a fault.
        notFound ? (
          <Card>
            <EmptyState title={t("fuel.off.title")} body={t("fuel.off.body")} />
          </Card>
        ) : (
          <ErrorState
            message={apiErrorMessage(error, t("fuel.loadFailed"))}
            onRetry={() => { void refetch(); }}
          />
        )
      )}

      {data && data.grades.length === 0 && (
        <Card>
          <EmptyState
            title={t("fuel.empty.title")}
            body={t("fuel.empty.body")}
            cta={(
              <ButtonLink to="/fuel/grades" perm="fuel_setup.update" tone="primary">
                {t("fuel.empty.cta")}
              </ButtonLink>
            )}
          />
        </Card>
      )}

      {data && data.grades.length > 0 && (
        <>
          {serverError && failed.size > 0 && (
            <Alert tone="error">
              <span className={styles.alertText}>{serverError}</span>
              <Button tone="secondary" size="sm" onClick={() => { void saveAgain(); }}>
                {t("common.retry")}
              </Button>
            </Alert>
          )}
          {data.unset.length > 0 && (
            <Alert tone="warning">
              <span className={styles.alertText}>
                {t("fuel.unset", {
                  grades: data.unset.map((u) => t("fuel.unsetGrade", {
                    code: u.code,
                    gallons: fmtQuantity(u.gallons),
                    amount: fmtMoney2(u.amount_cents / 100),
                  })).join(", "),
                })}
              </span>
              <ButtonLink to="/fuel/grades" perm="fuel_setup.update" tone="secondary" size="sm">
                {t("fuel.unsetLink")}
              </ButtonLink>
            </Alert>
          )}
          {!data.has_register_data && (
            <p className={styles.quiet}>{t("fuel.noRegister")}</p>
          )}

          <Card padding="0" className={styles.sheet}>
            <div className={styles.head} aria-hidden="true">
              <span>{t("fuel.col.grade")}</span>
              <span>{t("fuel.col.opening")}</span>
              <span>{t("fuel.col.delivered")}</span>
              <span>{t("fuel.col.sold")}</span>
              <span>{t("fuel.col.amount")}</span>
              <span>{t("fuel.col.books")}</span>
              <span>{t("fuel.col.closingInches")}</span>
              <span>{t("fuel.col.closingGallons")}</span>
              <span>{t("fuel.col.overShort")}</span>
            </div>
            {data.lines.map((line) => {
              const grade = grades.get(line.grade_id);
              if (!grade) return null;
              const row = rowOf(line.grade_id);
              return (
                <GradeRow
                  key={row}
                  grade={grade}
                  line={line}
                  box={boxes[row] ?? boxesOf(line)}
                  readOnly={!canEdit}
                  large={data.large_over_short_gallons}
                  onBox={(key, value) => setBox(row, key, value)}
                  onLeave={() => { void saveRow(line); }}
                  onUseRegister={(key) => { void saveRow(line, key); }}
                />
              );
            })}
            <div className={styles.totals}>
              <span className={styles.totalsLabel}>{t("fuel.total")}</span>
              <span className={styles.totalsSold}>
                <span className={styles.cellLabel}>{t("fuel.col.sold")}</span>
                {t("fuel.gal", { gallons: fmtQuantity(data.totals.gallons) })}
              </span>
              <span className={styles.totalsAmount}>
                <span className={styles.cellLabel}>{t("fuel.col.amount")}</span>
                {fmtMoney2(data.totals.amount_cents / 100)}
              </span>
            </div>
          </Card>

          <Card>
            <Field label={t("fuel.notes")}>
              <Textarea
                rows={3}
                value={notes}
                disabled={!canEdit}
                maxLength={1000}
                onChange={(e) => {
                  dirty.current.set(NOTES_KEY, (dirty.current.get(NOTES_KEY) ?? 0) + 1);
                  setNotes(e.target.value);
                }}
                onBlur={() => { void saveNotes(); }}
              />
            </Field>
          </Card>
        </>
      )}
      <ConfirmDialog {...guard.dialogProps} />
    </PageShell>
  );
}


/** One grade on the day. On a wide window it is a row of the table;
 *  on a phone, a card whose boxes carry their own labels. */
function GradeRow({
  grade, line, box, readOnly, large, onBox, onLeave, onUseRegister,
}: {
  grade: FuelGrade;
  line: FuelDayLine;
  box: Record<FieldKey, string>;
  readOnly: boolean;
  large: number;
  onBox: (key: FieldKey, value: string) => void;
  onLeave: () => void;
  onUseRegister: (key: "gallons_sold" | "amount_sold") => void;
}) {
  const t = useT();
  const tank = grade.kind === "tank";
  const typedGallons = parse(box.gallons_sold);
  const typedAmount = parse(box.amount_sold);
  const typedDelivered = parse(box.delivered_gallons);

  const box_ = (
    key: FieldKey, label: string, step: string, extra?: ReactNode,
  ) => (
    <div className={styles.cell} data-field={key}>
      <span className={styles.cellLabel}>{label}</span>
      <Input
        type="number" inputMode="decimal" step={step} min="0"
        aria-label={t("fuel.boxOf", { field: label, grade: grade.name })}
        value={box[key]}
        disabled={readOnly}
        onChange={(e) => onBox(key, e.target.value)}
      />
      {extra}
    </div>
  );

  return (
    <div
      className={styles.row}
      role="group"
      aria-label={grade.name}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) onLeave();
      }}
    >
      <div className={styles.gradeCell}>
        <span className={styles.gradeName}>{grade.name}</span>
        <span className={styles.gradeMeta}>
          {tank ? t("fuel.gradeNumber", { code: grade.code }) : mixText(grade, t)}
        </span>
      </div>

      {tank ? (
        <div className={styles.cell} data-field="opening">
          <span className={styles.cellLabel}>{t("fuel.col.opening")}</span>
          <Opening line={line} />
        </div>
      ) : <div className={styles.blank} aria-hidden="true" />}

      {tank
        ? box_("delivered_gallons", t("fuel.col.delivered"), "0.001", (<>
          {line.invoice_gallons != null && (
            <RegisterFigure
              className={styles.reg}
              value={fmtQuantity(line.invoice_gallons)}
              text={line.invoice_cost_per_gallon_cents != null
                ? t("fuel.inv.caption", {
                  gallons: fmtQuantity(line.invoice_gallons),
                  cost: fmtMoney2(line.invoice_cost_per_gallon_cents / 100),
                })
                : t("fuel.inv.captionNoCost", { gallons: fmtQuantity(line.invoice_gallons) })}
              differs={typedDelivered == null
                || Math.abs(typedDelivered - line.invoice_gallons) > 0.0005}
            />
          )}
          {line.delivery_again_day && (
            <span className={`${styles.caption} ${styles.warn}`}>
              {t("fuel.deliveryAgain", { date: formatDate(line.delivery_again_day) })}
            </span>
          )}
        </>))
        : <div className={styles.blank} aria-hidden="true" />}

      {box_("gallons_sold", t("fuel.col.sold"), "0.001", (
        <RegisterCaption
          register={line.register_gallons}
          typed={typedGallons}
          text={t("fuel.gal", {
            gallons: fmtQuantity(line.register_gallons ?? 0),
          })}
          readOnly={readOnly}
          onUse={() => onUseRegister("gallons_sold")}
        />
      ))}
      {box_("amount_sold", t("fuel.col.amount"), "0.01", (
        <RegisterCaption
          register={line.register_amount_cents == null
            ? null : line.register_amount_cents / 100}
          typed={typedAmount}
          text={fmtMoney2((line.register_amount_cents ?? 0) / 100)}
          readOnly={readOnly}
          onUse={() => onUseRegister("amount_sold")}
        />
      ))}

      {tank ? (
        <div className={styles.cell} data-field="books">
          <span className={styles.cellLabel}>{t("fuel.col.books")}</span>
          <span className={styles.figure}>
            {line.books_gallons == null ? "—" : fmtQuantity(line.books_gallons)}
          </span>
          {line.blend_out_gallons > 0 && (
            <span className={styles.caption}>
              {t("fuel.blendOut", { gallons: fmtQuantity(line.blend_out_gallons) })}
            </span>
          )}
        </div>
      ) : <div className={styles.blank} aria-hidden="true" />}

      {tank
        ? box_("closing_inches", t("fuel.col.closingInches"), "0.01")
        : <div className={styles.blank} aria-hidden="true" />}
      {tank
        ? box_("closing_gallons", t("fuel.col.closingGallons"), "0.001")
        : <div className={styles.blank} aria-hidden="true" />}

      {tank ? (
        <div className={styles.cell} data-field="over_short">
          <span className={styles.cellLabel}>{t("fuel.col.overShort")}</span>
          <OverShort line={line} large={large} />
        </div>
      ) : <div className={styles.blank} aria-hidden="true" />}
    </div>
  );
}

function mixText(grade: FuelGrade, t: ReturnType<typeof useT>): string {
  if (grade.blend.length === 0) return t("fuel.mixNotSet");
  return grade.blend
    .map((p) => t("fuel.mixPart", {
      percent: fmtQuantity(p.percent), grade: p.source_name,
    }))
    .join(" · ");
}

function Opening({ line }: { line: FuelDayLine }) {
  const t = useT();
  if (line.opening_gallons == null) {
    return <span className={styles.caption}>{t("fuel.noStickYet")}</span>;
  }
  return (
    <>
      <span className={styles.figure}>{fmtQuantity(line.opening_gallons)}</span>
      {line.opening_estimated ? (
        <span className={`${styles.caption} ${styles.warn}`}>
          {t("fuel.estimated", { date: formatDate(line.opening_from) })}
        </span>
      ) : line.opening_inches != null ? (
        <span className={styles.caption}>
          {t("fuel.inches", { inches: fmtQuantity(line.opening_inches) })}
        </span>
      ) : null}
    </>
  );
}

function OverShort({ line, large }: { line: FuelDayLine; large: number }) {
  const t = useT();
  const value = line.over_short_gallons;
  if (value == null) {
    return (
      <>
        <span className={styles.figure}>—</span>
        {line.sold_missing_day && (
          <span className={`${styles.caption} ${styles.warn}`}>
            {t("fuel.soldMissing", { date: formatDate(line.sold_missing_day) })}
          </span>
        )}
        {!line.sold_missing_day && line.sold_no_tank && (
          <span className={`${styles.caption} ${styles.warn}`}>
            {t("fuel.soldNoTank", { grade: line.sold_no_tank })}
          </span>
        )}
      </>
    );
  }
  const sign = value > 0 ? "+" : "";
  return (
    <>
      <span className={`${styles.figure} ${value < 0 ? styles.negative : ""}`}>
        {sign}{fmtQuantity(value)}
      </span>
      {line.large_over_short && (
        <span className={styles.stick}>
          <Pill tone="warning" dot>{t("fuel.checkStick")}</Pill>
          <InfoTip text={t("fuel.checkStickTip", { gallons: fmtQuantity(large) })} />
        </span>
      )}
    </>
  );
}

/** Under a sold box: the register's figure (shared with the daily
 *  book), matching or not, with "Use". 0 when the register sent
 *  nothing (owner, 2026-12-11), with no "Use": nothing to take. */
function RegisterCaption({
  register, typed, text, readOnly, onUse,
}: {
  register: number | null | undefined;
  typed: number | null;
  text: string;
  readOnly: boolean;
  onUse: () => void;
}) {
  const differs = register == null
    ? typed != null && Math.abs(typed) > 0.0005
    : typed == null || Math.abs(typed - register) > 0.0005;
  return (
    <RegisterFigure
      className={styles.reg}
      value={text}
      differs={differs}
      onUse={readOnly || register == null ? undefined : onUse}
    />
  );
}
