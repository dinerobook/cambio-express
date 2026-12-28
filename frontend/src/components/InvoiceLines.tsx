import {
  memo, useCallback, useEffect, useId, useMemo, useRef, useState,
  type KeyboardEvent, type ReactNode,
} from "react";
import { flushSync } from "react-dom";

import { useDepartments, type Department } from "../api/dayclose";
import type { ScanLookup } from "../api/catalog";
import { fmtMoney2, fmtNumber, fmtQuantity } from "../lib/formatters";
import {
  addScan, asCharge, chargeLine, costOfOne, isCharge, isNew, isUsed,
  lineAmount, lineProblem, needsCaseSize, newItemGap, newItemLines,
  patchNewItem, stepped, withCaseSize, withCost, withTotal, withUnit,
  type BuyUnit, type LineDraft,
} from "../lib/invoiceLines";
import { marginOf } from "../lib/itemPrice";
import { hasPermission } from "../lib/permissions";
import { InvoiceScan, type ScanHandle, type Waiting } from "./InvoiceScan";
import {
  Button, EmptyState, ErrorState, Field, Input, MoneyInput, Pill,
  Section, Select, useToast,
} from "./ui";
import styles from "./InvoiceLines.module.css";
import { t, tn, tNodes, useT } from "../i18n";

// The items of a purchase invoice (routes/PurchaseInvoiceForm.tsx).
// Scan an item and its line appears right under the box, already filled
// the way it was bought the last time; the same item again counts one
// more. A code nobody sells here yet is a line at once too, marked
// "New item": its name, department and price can be typed when there is
// time. By the case or by the piece, the line says what ONE comes to.

/** What the last scan did. */
interface Said { name: string; quantity: string; back: boolean; fresh: boolean }

/** What a line may do to the list; the same functions all the time, so
 *  one changed line draws only itself. */
interface LineActions {
  patch: (key: string, change: (line: LineDraft) => LineDraft) => void;
  patchNew: (code: string, change: Parameters<typeof patchNewItem>[2]) => void;
  remove: (line: LineDraft, byKeyboard: boolean) => void;
  toCharge: (line: LineDraft) => void;
}

/** Which missing things a line shows: none before Save was pressed. */
export type Checked = "no" | "save" | "verify";

const amount = (line: LineDraft) => (line.unit === "case"
  ? tn("invForm.nCases", Number(line.quantity) || 0, fmtQuantity)
  : tn("invForm.nPieces", Number(line.quantity) || 0, fmtQuantity));

export function InvoiceLines({
  lines, setLines, checked, onWaiting, onScan, onAdded,
}: {
  lines: LineDraft[];
  setLines: (next: LineDraft[]) => void;
  checked: Checked;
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
  // "Show only these": the lines put out of sight, by their key. A line
  // finished meanwhile stays: nothing goes away under the hands.
  const [hidden, setHidden] = useState<ReadonlySet<string> | null>(null);

  // The lines as they are when a lookup comes back, not when it left.
  const now = useRef(lines);
  useEffect(() => { now.current = lines; }, [lines]);
  const put = useCallback((next: LineDraft[]) => {
    now.current = next;
    setLines(next);
  }, [setLines]);

  const onFound = useCallback((
    found: ScanLookup, back: boolean, times: number, named = "",
  ) => {
    // Named by hand, a line that was scanned gets its name, not one more.
    const nameless = named !== "" && now.current.some((l) => (
      isNew(l) && l.code === found.code && l.sentBack === back));
    const added = addScan(now.current, found, back, nameless ? 0 : times);
    const next = named ? patchNewItem(added, found.code, { name: named }) : added;
    const [line] = next;
    put(next);
    setSaid({
      name: line.name || line.code, quantity: amount(line), back,
      fresh: isNew(line),
    });
    setHot((cur) => ({ key: line.key, n: (cur?.n ?? 0) + 1 }));
    setHidden((cur) => cur && new Set([...cur].filter((key) => key !== line.key)));
    // Typed by hand, the rest is too: on to its first box.
    if (named) setTimeout(() => list.current?.querySelector("input")?.focus());
    onAdded();
  }, [put, onAdded]);

  const nameOf = useCallback((code: string) => (
    now.current.find((l) => isNew(l) && l.code === code)?.name.trim() ?? ""), []);

  // A scan while the cursor is in a box of a line leaves the line as it
  // was: also its cost, which is kept finer than the box shows it.
  const onScanStart = useCallback(() => now.current, []);
  const taken = useCallback((code: string, before: LineDraft[]) => {
    const at = document.activeElement?.closest<HTMLElement>("[data-line]")?.dataset.line;
    const was = before.find((l) => l.key === at);
    if (was) put(now.current.map((l) => (l.key === at ? was : l)));
    return onScan(code);
  }, [put, onScan]);

  // Never under the bar at the bottom: seen without a hand on the mouse.
  useEffect(() => {
    if (hot == null) return;
    list.current?.firstElementChild?.scrollIntoView?.({ block: "nearest" });
  }, [hot]);

  const putBack = useCallback((line: LineDraft, at: number) => {
    const rest = now.current.filter((l) => l.key !== line.key);
    put([...rest.slice(0, at), line, ...rest.slice(at)]);
  }, [put]);
  // "Undo" is about this page: it goes when the page does.
  const undos = useRef<(() => void)[]>([]);
  useEffect(() => () => undos.current.forEach((close) => close()), []);
  const actions: LineActions = useMemo(() => {
    const undo = (line: LineDraft, message: string) => {
      const at = now.current.findIndex((l) => l.key === line.key);
      undos.current.push(toast({
        message, tone: "info", duration: 9000,
        action: { label: t("bell.undo"), onClick: () => putBack(line, at) },
      }));
    };
    return {
      patch: (key, change) =>
        put(now.current.map((l) => (l.key === key ? change(l) : l))),
      patchNew: (code, change) => put(patchNewItem(now.current, code, change)),
      remove: (line, byKeyboard) => {
        if (isUsed(line)) {
          undo(line, t("invForm.removed", {
            name: line.name || line.code || t("invForm.charge"),
          }));
        }
        put(now.current.filter((l) => l.key !== line.key));
        // The button is gone; on a phone the keyboard stays down.
        if (byKeyboard) scan.current?.focus();
      },
      toCharge: (line) => {
        undo(line, t("invForm.notItemDone", { name: line.name || line.code }));
        put(now.current.map((l) => (l.key === line.key ? asCharge(l) : l)));
      },
    };
  }, [put, putBack, toast]);

  function addCharge() {
    put([...now.current, chargeLine(sentBack)]);
    setTimeout(() => {
      list.current?.querySelector<HTMLInputElement>("li:last-child input")?.focus();
    });
  }

  /** Enter goes on to the next box and from a line's last one to the
   *  scan box; it never saves a half-typed invoice. */
  const onEnter = useCallback((e: KeyboardEvent<HTMLLIElement>) => {
    if (e.key !== "Enter" || !(e.target instanceof HTMLInputElement)) return;
    e.preventDefault();
    const boxes = [...e.currentTarget.querySelectorAll<HTMLInputElement | HTMLSelectElement>(
      "input, select",
    )];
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
  const boxesOn = new Set(fresh.map((l) => l.key));
  const toFinish = fresh.filter((l) => newItemGap(l, departments) != null);
  const noDepartment = fresh.filter(
    (l) => !departments.some((d) => d.id === l.departmentId),
  );
  const open = new Set(toFinish.map((l) => l.code));
  const others = lines.filter((l) => !(isNew(l) && open.has(l.code)));
  const wrong = (l: LineDraft) => checked !== "no" && isUsed(l) && (
    lineProblem(l) != null
    || (checked === "verify" && (needsCaseSize(l) || (isNew(l) && open.has(l.code))))
  );
  const shown = hidden == null
    ? lines : lines.filter((l) => !hidden.has(l.key) || wrong(l));

  function departmentForAll(id: number) {
    const codes = new Set(noDepartment.map((l) => l.code));
    put(now.current.map((l) => (
      isNew(l) && codes.has(l.code) ? { ...l, departmentId: id } : l
    )));
  }

  const used = lines.filter(isUsed).length;
  return (
    <Section title={used > 0 ? t("invForm.itemsCount", { count: fmtNumber(used) }) : t("invForm.items")}>
      <InvoiceScan
        ref={scan} sentBack={sentBack} onSentBack={setSentBack}
        onFound={onFound} onWaiting={onWaiting}
        onScanStart={onScanStart} onScan={taken} onCharge={addCharge} nameOf={nameOf}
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
      {loaded.isError && fresh.length > 0 && (
        <ErrorState
          message={t("invForm.departmentsFailed")}
          onRetry={() => { void loaded.refetch(); }}
        />
      )}
      {(toFinish.length > 0 || hidden != null) && (
        <div className={styles.finish}>
          <strong>
            {toFinish.length > 0
              ? tn("invForm.toFinish", toFinish.length, fmtNumber)
              : t("invForm.allFinished")}
          </strong>
          {noDepartment.length > 1 && departments.length > 0 && (
            <label className={styles.forAll}>
              {t("invForm.departmentForAll")}
              <Select value="" onChange={(e) => departmentForAll(Number(e.target.value))}>
                <DepartmentOptions departments={departments} />
              </Select>
            </label>
          )}
          {(hidden != null || others.length > 0) && (
            <Button
              tone="secondary" className={styles.only}
              onClick={() => setHidden(
                hidden == null ? new Set(others.map((l) => l.key)) : null,
              )}
            >
              {t(hidden == null ? "invForm.onlyThese" : "invForm.showAll")}
            </Button>
          )}
        </div>
      )}
      {lines.length === 0 ? (
        <EmptyState title={t("invForm.emptyTitle")} body={t(
          hasPermission("catalog", "read") ? "invForm.emptyBody" : "invForm.emptyBodyCode",
        )} />
      ) : (
        <div className={styles.lines}>
          <div className={`${styles.columns} ${styles.head}`} aria-hidden="true">
            <span>{t("posTx.colItem")}</span>
            <span>{t("invForm.quantity")}</span>
            <span>{t("invForm.boughtBy")}</span>
            <span>{t("invForm.inCase")}</span>
            <span className={styles.right}>{t("invForm.cost")}</span>
            <span className={styles.right}>{t("invForm.total")}</span>
            <span />
          </div>
          <ol ref={list} className={styles.list}>
            {shown.map((line) => (
              <Line
                key={line.key} line={line} boxes={boxesOn.has(line.key)}
                departments={departments} checked={checked} actions={actions}
                flash={hot?.key === line.key ? hot.n % 2 : null}
                onEnter={onEnter}
              />
            ))}
          </ol>
        </div>
      )}
    </Section>
  );
}

function DepartmentOptions({ departments }: { departments: Department[] }) {
  return (
    <>
      <option value="" disabled>{t("invForm.pickOne")}</option>
      {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
    </>
  );
}

const Line = memo(function Line({
  line, boxes, departments, checked, actions, flash, onEnter,
}: {
  line: LineDraft;
  /** The new item's name, department and price are typed here. */
  boxes: boolean;
  departments: Department[];
  checked: Checked;
  actions: LineActions;
  flash: number | null;
  onEnter: (e: KeyboardEvent<HTMLLIElement>) => void;
}) {
  useT(); // re-render on a language switch
  const fresh = isNew(line);
  const charge = isCharge(line);
  const byCase = line.unit === "case";
  const name = line.name || line.code || t("invForm.charge");
  const problem = checked !== "no" && isUsed(line) ? lineProblem(line) : null;
  const gap = checked === "verify" && boxes ? newItemGap(line, departments) : null;
  const change = (next: (l: LineDraft) => LineDraft) => actions.patch(line.key, next);
  return (
    <li
      className={styles.line} onKeyDown={onEnter} data-line={line.key}
      data-new={fresh || undefined} data-flash={flash ?? undefined}
    >
      <div className={styles.columns}>
        <div className={styles.who}>
          {fresh ? (
            <span className={styles.tags}>
              <Pill tone="warning">{t("invForm.newItem")}</Pill>
              <span className={styles.code}>{line.code}</span>
              {!boxes && line.name && <strong>{line.name}</strong>}
            </span>
          ) : charge ? (
            <Field label={t("invForm.charge")}>
              <Input
                type="text" value={line.name} maxLength={160}
                placeholder={t("invForm.chargeExample")}
                aria-label={t("invForm.chargeLabel")}
                onChange={(e) => {
                  const typed = e.target.value;
                  change((l) => ({ ...l, name: typed }));
                }}
              />
            </Field>
          ) : <strong className={styles.name}>{line.name}</strong>}
          {line.sentBack && (
            <span className={styles.tags}>
              <Pill tone="warning">{t("bought.sentBack")}</Pill>
              <button
                type="button" className="ds-link"
                onClick={() => change((l) => ({ ...l, sentBack: false }))}
              >
                {t("invForm.itCameIn")}
              </button>
            </span>
          )}
          <Reading line={line} />
        </div>
        <Quantity
          line={line} name={name}
          error={problem === "quantity" ? t("invForm.quantityNeeded") : undefined}
          change={change}
        />
        {charge ? <><span className={styles.none} /><span className={styles.none} /></> : (
          <>
            <Field label={t("invForm.boughtBy")}>
              <Select
                value={line.unit}
                aria-label={t("invForm.boughtByOf", { name })}
                onChange={(e) => {
                  const unit = e.target.value as BuyUnit;
                  change((l) => withUnit(l, unit));
                }}
              >
                <option value="case">{t("invForm.case")}</option>
                <option value="each">{t("invForm.each")}</option>
              </Select>
            </Field>
            {byCase ? (
              <Field
                label={t("invForm.inCase")}
                error={problem === "caseSize" ? t("invForm.tooMuch")
                  : checked === "verify" && needsCaseSize(line)
                    ? t("invForm.caseNeeded") : undefined}
              >
                <Input
                  type="text" inputMode="numeric" value={line.caseSize}
                  maxLength={20} className={styles.number} autoComplete="off"
                  aria-label={t("invForm.inCaseOf", { name })}
                  onChange={(e) => {
                    const typed = e.target.value;
                    change((l) => withCaseSize(l, typed));
                  }}
                />
              </Field>
            ) : <span className={styles.none} />}
          </>
        )}
        <MoneyInput
          label={t("invForm.cost")} aria-label={t("invForm.costOf", { name })}
          value={line.cost} placeholder="0.00" prefix=""
          onChange={(cost) => change((l) => withCost(l, cost))}
          error={problem === "cost" ? t("invForm.tooMuch") : undefined}
          allowNegative fullWidth dense
        />
        <div className={styles.total}>
          <MoneyInput
            label={t("invForm.total")} aria-label={t("invForm.totalOf", { name })}
            value={lineAmount(line)} placeholder="0.00" prefix=""
            onChange={(total) => change((l) => withTotal(l, total))}
            error={problem === "total" ? t("invForm.tooMuch") : undefined}
            allowNegative fullWidth dense
          />
        </div>
        <Button
          tone="ghost" className={styles.remove}
          aria-label={t("invForm.removeOf", { name })}
          onClick={(e) => actions.remove(line, e.detail === 0)}
        >
          {t("invForm.remove")}
        </Button>
      </div>
      {boxes && (
        <div className={styles.fill}>
          <Field
            label={t("pb.itemName")}
            error={gap === "name" ? t("invForm.nameNeeded") : undefined}
          >
            <Input
              type="text" value={line.name} maxLength={160}
              aria-label={t("invForm.nameOf", { code: line.code })}
              onChange={(e) => actions.patchNew(line.code, { name: e.target.value })}
            />
          </Field>
          {departments.length > 0 && (
            <Field
              label={t("dept.colDepartment")}
              error={gap === "department" ? t("invForm.departmentNeeded") : undefined}
            >
              <Select
                aria-label={t("invForm.departmentOf", { code: line.code })}
                value={departments.some((d) => d.id === line.departmentId)
                  ? String(line.departmentId) : ""}
                onChange={(e) => actions.patchNew(
                  line.code, { departmentId: Number(e.target.value) },
                )}
              >
                <DepartmentOptions departments={departments} />
              </Select>
            </Field>
          )}
          <MoneyInput
            label={t("invForm.sellsAt")} value={line.price} fullWidth
            aria-label={t("invForm.sellsAtOf", { code: line.code })}
            onChange={(price) => actions.patchNew(line.code, { price })}
            error={problem === "price" ? t("invForm.tooMuch")
              : gap === "price" ? t("invForm.priceNeeded") : undefined}
          />
          <Button
            tone="ghost" className={styles.notItem}
            aria-label={t("invForm.notItemOf", { name })}
            onClick={() => actions.toCharge(line)}
          >
            {t("invForm.notItem")}
          </Button>
        </div>
      )}
    </li>
  );
});

/** What one costs on this line, and what that means for the price. */
function Reading({ line }: { line: LineDraft }) {
  if (isCharge(line)) return <p className={styles.reading}>{t("invForm.isCharge")}</p>;
  const one = costOfOne(line);
  if (one == null) {
    return (
      <p className={styles.reading}>
        {t(line.cost > 0 && needsCaseSize(line)
          ? "invForm.typeCase" : "invForm.typeCost")}
      </p>
    );
  }
  const was = line.counted ? 0 : line.book.cost;
  const price = isNew(line) ? line.price : line.book.price;
  const margin = marginOf(price, one);
  const parts: ReactNode[] = [
    tNodes("invForm.oneCosts", { amount: <strong>{fmtMoney2(one)}</strong> }),
  ];
  if (was > 0 && one !== was) {
    parts.push(
      <span className={one > was ? styles.up : undefined}>
        {one > was ? "▲ " : "▼ "}{t("invForm.was", { amount: fmtMoney2(was) })}
      </span>,
    );
  }
  if (price > 0) parts.push(t("invForm.sellsFor", { amount: fmtMoney2(price) }));
  if (margin != null) {
    parts.push(
      <span className={margin < 0 ? styles.up : undefined}>
        {t("invForm.margin", { percent: String(Math.round(margin)) })}
      </span>,
    );
  }
  return (
    <p className={styles.reading}>
      {parts.map((part, i) => <span key={i}>{part}</span>)}
    </p>
  );
}

/** How many: a big minus and plus around the number. */
function Quantity({ line, name, error, change }: {
  line: LineDraft;
  name: string;
  error?: string;
  change: (next: (l: LineDraft) => LineDraft) => void;
}) {
  const id = useId();
  return (
    <div
      className={error ? "ds-field ds-field--invalid" : "ds-field"}
    >
      <span className="ds-field__label" aria-hidden="true">{t("invForm.quantity")}</span>
      <div className={styles.step} data-invalid={error ? true : undefined}>
        <button
          type="button" aria-label={t("invForm.oneLess", { name })}
          onClick={() => change((l) => stepped(l, -1))}
        >
          −
        </button>
        <input
          type="text" inputMode="decimal" autoComplete="off" value={line.quantity}
          aria-label={t("invForm.quantityOf", { name })}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? id : undefined}
          onFocus={(e) => e.target.select()}
          onChange={(e) => {
            const typed = e.target.value.replace(/[^\d.]/g, "").replace(/(\..*)\./g, "$1");
            change((l) => ({ ...l, quantity: typed }));
          }}
        />
        <button
          type="button" aria-label={t("invForm.oneMore", { name })}
          onClick={() => change((l) => stepped(l, 1))}
        >
          +
        </button>
      </div>
      {error && <span id={id} className="ds-field__error">{error}</span>}
    </div>
  );
}
