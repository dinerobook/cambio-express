import {
  useEffect, useRef, useState, type KeyboardEvent,
} from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  lookupScanCode, type PriceBookItem, type ScanLookup,
} from "../api/catalog";
import { useDepartments } from "../api/dayclose";
import { apiErrorMessage } from "../lib/api";
import { fmtMoney2 } from "../lib/formatters";
import {
  addItem, costOfOne, EMPTY_LINE, lineProblem, moneyDraft, withUnit,
  workedOut, type BuyUnit, type LineDraft,
} from "../lib/invoiceLines";
import { hasPermission } from "../lib/permissions";
import { useInTurn } from "../lib/useInTurn";
import { NewItemModal } from "./PriceBookForms";
import { ScanBox } from "./ScanBox";
import {
  Alert, Button, Checkbox, Field, Input, MoneyInput, Select, type AlertTone,
} from "./ui";
import styles from "./InvoiceLines.module.css";
import { t, useT } from "../i18n";

// The lines of a purchase invoice (routes/PurchaseInvoiceForm.tsx).
// The scan box stands under the last line: scan an item and its line
// appears right above, already filled the way it was bought the last
// time. By the case or by the piece, the line says what ONE comes to.

/** What the last scan did; `scan` = a code nobody sells here yet. */
interface Notice {
  tone: AlertTone;
  text: string;
  scan?: { code: string; found: ScanLookup };
}

export function InvoiceLines({ lines, setLines, vendorId, checked }: {
  lines: LineDraft[];
  setLines: (next: LineDraft[]) => void;
  vendorId: number | null;
  /** Save was pressed: say what is still missing on each line. */
  checked: boolean;
}) {
  useT(); // re-render on a language switch
  const qc = useQueryClient();
  const inTurn = useInTurn();
  // Adding an item is the price book's Edit right, as on its own page.
  const canAddItem = hasPermission("catalog", "update");
  const [code, setCode] = useState("");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [adding, setAdding] = useState<Notice["scan"] | null>(null);
  const box = useRef<HTMLDivElement>(null);
  // The lines as they are when a lookup comes back, not when it left.
  const now = useRef(lines);
  useEffect(() => { now.current = lines; }, [lines]);

  function put(next: LineDraft[]) {
    now.current = next;
    setLines(next);
  }
  const patch = (index: number, change: Partial<LineDraft>) =>
    put(now.current.map((l, i) => (i === index ? { ...l, ...change } : l)));

  function putIn(item: PriceBookItem) {
    const { lines: next, at, again } = addItem(now.current, item);
    put(next);
    setNotice(again ? {
      tone: "info",
      text: t("invForm.again", {
        name: item.name, n: at + 1, quantity: next[at].quantity,
      }),
    } : null);
  }

  /** The box empties at once, so the next one can be scanned while the
   *  last is on its way; they go in one after another. */
  function scanned() {
    const wanted = code.trim();
    if (!wanted) return;
    setCode("");
    void inTurn(async () => {
      try {
        const found = await lookupScanCode(wanted);
        if (found.item) putIn(found.item);
        else if (found.kind === "invalid") {
          setNotice({ tone: "error", text: `${wanted}: ${t("item.scanBad")}` });
        } else {
          setNotice({
            tone: "warning", scan: { code: wanted, found },
            text: t("itemList.notInBook", { code: wanted }),
          });
        }
      } catch (err) {
        setNotice({
          tone: "error",
          text: `${wanted}: ${apiErrorMessage(err, t("item.findFailed"))}`,
        });
      }
    });
  }

  function addPlain(description = "") {
    put([...now.current, { ...EMPTY_LINE, description }]);
    setNotice(null);
  }

  /** Enter goes on to the next box and from a line's last one to the
   *  scan box; it never saves a half-typed invoice. */
  function onEnter(e: KeyboardEvent<HTMLLIElement>) {
    if (e.key !== "Enter" || !(e.target instanceof HTMLInputElement)) return;
    e.preventDefault();
    const boxes = [...e.currentTarget.querySelectorAll<HTMLInputElement>(
      "input:not([type=checkbox])",
    )];
    const next = boxes[boxes.indexOf(e.target) + 1]
      ?? box.current?.querySelector("input");
    next?.focus();
    next?.select();
  }

  return (
    <>
      {lines.length > 0 && (
        <div className={styles.lines}>
          <div className={`${styles.columns} ${styles.head}`} aria-hidden="true">
            <span>{t("posTx.colItem")}</span>
            <span>{t("invForm.qty")}</span>
            <span>{t("invForm.boughtBy")}</span>
            <span>{t("invForm.inCase")}</span>
            <span>{t("invForm.unitCost")}</span>
            <span>{t("invForm.lineTotal")}</span>
          </div>
          <ol className={styles.list}>
            {lines.map((line, i) => (
              <li key={i} className={styles.line} onKeyDown={onEnter}>
                <Line
                  line={line} n={i + 1} checked={checked}
                  set={(change) => patch(i, change)}
                  onRemove={() => put(now.current.filter((_, j) => j !== i))}
                />
              </li>
            ))}
          </ol>
        </div>
      )}
      <div className={styles.add}>
        <ScanBox
          ref={box} label={t("invForm.scanLabel")} value={code}
          onChange={setCode} onEnter={scanned} button={t("itemList.addScanned")}
          placeholder={t("item.scanPlaceholder")}
        >
          <Button
            size="lg" tone="secondary" className={styles.plain}
            onClick={() => addPlain()}
          >
            {t("invForm.addPlain")}
          </Button>
        </ScanBox>
        {notice && (
          <Alert tone={notice.tone}>
            {notice.text}
            {notice.scan && (
              <div className="ds-alert-actions">
                {canAddItem && (
                  <Button size="sm" onClick={() => setAdding(notice.scan)}>
                    {t("invForm.addToPriceBook")}
                  </Button>
                )}
                <Button
                  size="sm" tone="secondary"
                  onClick={() => addPlain(
                    notice.scan?.found.product?.name ?? notice.scan?.code,
                  )}
                >
                  {t("invForm.addWithout")}
                </Button>
              </div>
            )}
          </Alert>
        )}
      </div>
      {adding && (
        <NewItem
          scan={adding} vendorId={vendorId}
          onClose={() => setAdding(null)}
          onDone={(item) => {
            putIn(item);
            setAdding(null);
            setNotice(null);
            void qc.invalidateQueries({ queryKey: ["catalog", "items"] });
          }}
        />
      )}
    </>
  );
}

function Line({ line, n, checked, set, onRemove }: {
  line: LineDraft;
  n: number;
  checked: boolean;
  set: (change: Partial<LineDraft>) => void;
  onRemove: () => void;
}) {
  const problem = checked ? lineProblem(line) : null;
  const byCase = line.unit === "case";
  const one = costOfOne(line);
  const was = line.book.cost;
  const moved = one != null && was > 0 && one !== was;
  return (
    <>
      <div className={styles.columns}>
        {line.itemId != null ? (
          <div className={styles.item}>
            <span className={styles.name}>{line.itemName}</span>
            <span className={styles.code}>{line.code}</span>
          </div>
        ) : (
          <div className={styles.item}>
            <Field label={t("invForm.description")}>
              <Input
                type="text" value={line.description} maxLength={160}
                placeholder={t("invForm.descriptionExample")}
                onChange={(e) => set({ description: e.target.value })}
              />
            </Field>
          </div>
        )}
        <Field
          label={t("invForm.qty")}
          error={problem === "quantity" ? t("invForm.quantityNeeded") : undefined}
        >
          <Input
            type="number" min={0} step="any" value={line.quantity}
            onChange={(e) => set({ quantity: e.target.value })}
          />
        </Field>
        {line.itemId != null || byCase ? (
          <Field label={t("invForm.boughtBy")}>
            <Select
              value={line.unit}
              onChange={(e) => set(withUnit(line, e.target.value as BuyUnit))}
            >
              <option value="each">{t("invForm.each")}</option>
              <option value="case">{t("invForm.case")}</option>
            </Select>
          </Field>
        ) : <span className={styles.none} />}
        {byCase ? (
          <Field
            label={t("invForm.inCase")}
            error={problem === "caseSize" ? t("invForm.caseNeeded") : undefined}
          >
            <Input
              type="text" inputMode="numeric" value={line.caseSize} maxLength={6}
              onChange={(e) => set({ caseSize: e.target.value.replace(/\D/g, "") })}
            />
          </Field>
        ) : <span className={styles.none} />}
        <MoneyInput
          label={t("invForm.unitCost")}
          aria-label={t("invForm.lineUnitCost", { n })}
          value={Number.parseFloat(line.unitCost) || 0}
          onChange={(value) => set({ unitCost: moneyDraft(value) })}
          fullWidth
        />
        <MoneyInput
          label={t("invForm.lineTotal")}
          aria-label={t("invForm.lineTotalOf", { n })}
          value={Number.parseFloat(line.lineTotal) || 0}
          placeholder={workedOut(line).toFixed(2)}
          onChange={(value) => set({ lineTotal: moneyDraft(value) })}
          fullWidth
        />
        <Button
          size="sm" tone="danger" className={styles.remove}
          aria-label={t("invForm.removeLine", { n })} onClick={onRemove}
        >
          {t("invForm.remove")}
        </Button>
      </div>
      <div className={styles.under}>
        {line.itemId != null && one != null && (byCase || moved) && (
          <span className={styles.one}>
            {t("invForm.eachCosts", { amount: fmtMoney2(one) })}
            {moved && (
              <span className={one > was ? styles.up : styles.down}>
                {t(one > was ? "invForm.wasLess" : "invForm.wasMore", {
                  amount: fmtMoney2(was),
                })}
              </span>
            )}
          </span>
        )}
        <Checkbox
          checked={line.sentBack} onChange={(sentBack) => set({ sentBack })}
        >
          {t("invForm.sentBack")}
        </Checkbox>
      </div>
    </>
  );
}

/** The short new item popup for a code the price book does not have.
 *  Mounted only while open, so the departments are read only then. */
function NewItem({ scan, vendorId, onClose, onDone }: {
  scan: NonNullable<Notice["scan"]>;
  vendorId: number | null;
  onClose: () => void;
  onDone: (item: PriceBookItem) => void;
}) {
  const departments = useDepartments();
  return (
    <NewItemModal
      prefill={{ code: scan.code, scan: scan.found, vendorId }}
      departments={departments.data?.departments ?? []}
      onClose={onClose}
      onDone={onDone}
    />
  );
}
