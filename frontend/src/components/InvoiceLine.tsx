import {
  memo, useState, type KeyboardEvent, type MouseEvent, type ReactNode,
} from "react";

import { usePriceGroups } from "../api/catalog";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import {
  asksPrice, costOfOne, hasNewPrice, isCharge, isPriced, isNew, isStoreUse, isUsed, lineAmount,
  lineName, lineProblem, marginBefore, needsCaseSize, otherMargin, priceNow,
  priceToKeep, withCaseSize, withCost, withDiscount, withTotal, withUnit,
  type BuyUnit, type LineDraft, type NewItemGap,
} from "../lib/invoiceLines";
import { cents, marginOf } from "../lib/itemPrice";
import { DepartmentPicker } from "./DepartmentPicker";
import { FinishButton } from "./InvoiceNewItem";
import { InvoiceQuantity } from "./InvoiceQuantity";
import { MarginInput } from "./MarginInput";
import {
  AppLink, Button, Checkbox, Field, Input, MoneyInput, Pill, Select,
} from "./ui";
import styles from "./InvoiceLine.module.css";
import { t, tn, tNodes, useT } from "../i18n";

// One line of a purchase invoice (InvoiceLines.tsx), in two rows (owner,
// 2026-12-29): what the paper says it cost, and what the customer pays
// for it now. The price is decided here, beside the cost that made it a
// question; it is the item's once the invoice is verified.

/** What a line may do to the list; the same functions all the time, so
 *  one changed line draws only itself. */
export interface LineActions {
  patch: (key: string, change: (line: LineDraft) => LineDraft) => void;
  /** What the customer pays: of the item, on every line it is about. */
  price: (line: LineDraft, price: number) => void;
  /** It does not go back to the vendor. */
  cameIn: (line: LineDraft) => void;
  department: (line: LineDraft, id: number) => void;
  remove: (line: LineDraft, byKeyboard: boolean) => void;
  finish: (code: string) => void;
}

/** Which missing things a line shows: none before Save was pressed. */
export type Checked = "no" | "save" | "verify";

/** A margin as it is said: 20%, 21.4%. */
const percent = (n: number) => String(Math.round(n * 10) / 10);

export const InvoiceLine = memo(function InvoiceLine({
  line, one, gap, checked, actions, mayPrice, flash, onEnter,
}: {
  line: LineDraft;
  /** What one costs now, over every line of the item (`costsOfOne`). */
  one: number | null;
  /** What a new item still misses. */
  gap: NewItemGap | null;
  checked: Checked;
  actions: LineActions;
  /** This person may give an item another price. */
  mayPrice: boolean;
  flash: number | null;
  onEnter: (e: KeyboardEvent<HTMLLIElement>) => void;
}) {
  useT(); // re-render on a language switch
  const fresh = isNew(line);
  const charge = isCharge(line);
  const byCase = line.unit === "case";
  const own = isStoreUse(line);
  const name = lineName(line);
  const problem = checked !== "no" && isUsed(line) ? lineProblem(line) : null;
  const change = (next: (l: LineDraft) => LineDraft) => actions.patch(line.key, next);
  const box = (label: string) => t("invForm.boxOf", { name, box: label });
  const cost = t(charge ? "invForm.cost" : byCase ? "pb.caseCost" : "item.costOfOne");
  const discount = t(byCase ? "pb.caseDiscount" : "invForm.discount");
  return (
    <li
      className={styles.line} onKeyDown={onEnter} data-line={line.key}
      data-new={fresh || undefined} data-flash={flash ?? undefined}
    >
      <div className={styles.top}>
        <div className={styles.who}>
          {fresh ? (
            <>
              {line.name && <strong className={styles.name}>{line.name}</strong>}
              <Pill tone="warning">{t("invForm.newItem")}</Pill>
            </>
          ) : charge ? (
            <>
              <Field label={t(own ? "invForm.storeUseLabel" : "invForm.charge")}>
                <Input
                  type="text" value={line.name} maxLength={160}
                  placeholder={t(own ? "invForm.storeUseExample" : "invForm.chargeExample")}
                  aria-label={t(own ? "invForm.storeUseLabel" : "invForm.chargeLabel")}
                  onChange={(e) => {
                    const typed = e.target.value;
                    change((l) => ({ ...l, name: typed }));
                  }}
                />
              </Field>
              <Checkbox
                checked={own}
                aria-label={t("invForm.storeUseOf", { name })}
                onChange={(storeUse) => change((l) => ({ ...l, storeUse }))}
              >
                {t("invForm.storeUse")}
              </Checkbox>
            </>
          ) : (
            <strong className={styles.name}>
              <AppLink to={`/price-book/${line.itemId}`} fallback="text">
                {line.name}
              </AppLink>
            </strong>
          )}
          {line.code && (
            <span className={styles.code}>{t("item.upc")} {line.code}</span>
          )}
          {line.sentBack && (
            <span className={styles.back}>
              <Pill tone="warning">{t("bought.sentBack")}</Pill>
              <button
                type="button" className="ds-link"
                onClick={() => actions.cameIn(line)}
              >
                {t("invForm.itCameIn")}
              </button>
            </span>
          )}
          {fresh && (
            <FinishButton line={line} open={gap != null} onFinish={actions.finish} />
          )}
        </div>
        <Button
          tone="ghost" className={styles.remove}
          aria-label={t("invForm.removeOf", { name })}
          onClick={(e) => actions.remove(line, e.detail === 0)}
        >
          {t("invForm.remove")}
        </Button>
      </div>
      <div className={styles.boxes} data-no-case={charge || !byCase || undefined}>
        <InvoiceQuantity
          line={line} name={name} patch={actions.patch}
          error={problem === "quantity" ? t("invForm.quantityNeeded") : undefined}
        />
        {!charge && (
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
        )}
        {!charge && byCase && (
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
        )}
        <div className={styles.cost}>
          <MoneyInput
            label={cost} aria-label={box(cost)}
            value={line.cost} placeholder="0.00" prefix=""
            onChange={(next) => change((l) => withCost(l, next))}
            error={problem === "cost" ? t("invForm.tooMuch") : undefined}
            allowNegative fullWidth dense
          />
        </div>
        {!charge && (
          <MoneyInput
            label={discount} aria-label={box(discount)}
            value={line.discount} placeholder="0.00" prefix=""
            onChange={(next) => change((l) => withDiscount(l, next))}
            error={problem === "discount" ? t("invForm.discountTooMuch") : undefined}
            allowNegative fullWidth dense
          />
        )}
        <div className={styles.total}>
          <MoneyInput
            label={t("invForm.total")} aria-label={box(t("invForm.total"))}
            value={lineAmount(line)} placeholder="0.00" prefix=""
            onChange={(total) => change((l) => withTotal(l, total))}
            error={problem === "total" ? t("invForm.tooMuch") : undefined}
            allowNegative fullWidth dense
          />
        </div>
      </div>
      <UnitCost line={line} one={one} />
      {!asksPrice(line) ? <PriceToRead line={line} one={one} />
        : fresh || mayPrice ? (
          <PriceBoxes
            line={line} one={one ?? 0} gap={checked === "verify" ? gap : null}
            name={name} tooMuch={problem === "price"} actions={actions}
          />
        ) : <PriceToRead line={line} one={one} />}
    </li>
  );
});

/** What one costs on this line, and what that is beside the last time. */
function UnitCost({ line, one }: { line: LineDraft; one: number | null }) {
  if (isCharge(line)) {
    return (
      <p className={styles.reading}>
        {t(isStoreUse(line) ? "invForm.isStoreUse" : "invForm.isCharge")}
      </p>
    );
  }
  if (one == null) {
    // Free goods: all of it is taken off.
    const free = line.cost > 0 && line.discount >= line.cost;
    return (
      <p className={styles.reading}>
        {t(free ? "invForm.isFree"
          : line.cost > 0 && needsCaseSize(line) ? "invForm.typeCase" : "invForm.typeCost")}
      </p>
    );
  }
  const was = line.counted ? 0 : line.book.cost;
  const amount = { amount: fmtMoney2(was) };
  return (
    <p className={styles.reading}>
      <span>
        {tNodes(one !== costOfOne(line) ? "invForm.oneCostsAll"
          : line.discount > 0 ? "invForm.oneCostsOff" : "invForm.oneCosts", {
          amount: <strong>{fmtMoney2(one)}</strong>,
        })}
      </span>
      {was > 0 && one !== was && (one > was ? (
        <span className={styles.up}>▲ {t("invForm.wentUp", amount)}</span>
      ) : (
        <span className={styles.down}>▼ {t("invForm.wentDown", amount)}</span>
      ))}
    </p>
  );
}

/** Who may not change prices, and what is in the stock already. */
function PriceToRead({ line, one }: { line: LineDraft; one: number | null }) {
  if (isCharge(line) || line.sentBack) return null;
  if (line.book.price == null) {
    return <p className={styles.reading}>{t("item.priceRequired")}</p>;
  }
  const margin = one == null ? null : marginOf(priceNow(line), one);
  return priceNow(line) > 0 && (
    <div className={styles.reading}>
      <span>{t("item.retailPrice")} <strong>{fmtMoney2(priceNow(line))}</strong></span>
      {margin != null && <span>{t("invForm.marginIs", { percent: percent(margin) })}</span>}
      <NewPrice line={line} />
    </div>
  );
}

function PriceBoxes({ line, one, gap, name, tooMuch, actions }: {
  line: LineDraft;
  /** 0 = not known yet. */
  one: number;
  gap: NewItemGap | null;
  name: string;
  tooMuch: boolean;
  actions: LineActions;
}) {
  // As typed, while typed: an emptied box is not the old price yet.
  const [typed, setTyped] = useState<number | null>(null);
  const price = typed ?? priceNow(line);
  const box = (label: string) => t("invForm.boxOf", { name, box: label });
  const keep = priceToKeep(line, one || null);

  function use(e: MouseEvent<HTMLButtonElement>, next: number) {
    // The button is gone after it; on a phone the keyboard stays down.
    if (e.detail === 0) {
      e.currentTarget.closest("li")?.querySelector<HTMLElement>("[data-price] input")?.focus();
    }
    actions.price(line, next);
  }

  return (
    <div className={styles.sells}>
      <p className={styles.band}>{t("item.youCharge")}</p>
      <div className={styles.boxes}>
        <div className={styles.key} data-price onBlur={() => setTyped(null)}>
          <MoneyInput
            label={t("item.retailPrice")} aria-label={box(t("item.retailPrice"))}
            value={price} placeholder="0.00" prefix="" fullWidth dense
            onChange={(next) => { setTyped(next); actions.price(line, next); }}
            error={tooMuch ? t("invForm.tooMuch")
              : gap === "price" ? t("invForm.priceNeeded") : undefined}
          />
        </div>
        <div className={styles.key}>
          <MarginInput
            aria-label={box(t("item.margin"))} dense
            price={priceNow(line)} cost={one}
            onPrice={(next) => actions.price(line, next)}
          />
        </div>
        {isNew(line) && (
          <div className={styles.department}>
            <DepartmentPicker
              label={t("dept.colDepartment")} value={line.departmentId}
              onPick={(id) => actions.department(line, id)}
              error={gap === "department" ? t("invForm.departmentNeeded") : undefined}
            />
          </div>
        )}
        <Makes line={line} one={one} />
      </div>
      {(keep != null || isPriced(line)) && !isNew(line) && (
        <div className={styles.reading}>
          <NewPrice line={line} />
          {keep != null && (
            <span className={styles.keep}>
              {t(keep.isGoal ? "invForm.toReach" : "invForm.toKeep", {
                percent: percent(keep.margin),
              })}
              <Button
                size="sm" tone="secondary"
                aria-label={box(t("checks.use", { price: fmtMoney2(keep.price) }))}
                onClick={(e) => use(e, keep.price)}
              >
                {t("checks.use", { price: fmtMoney2(keep.price) })}
              </Button>
            </span>
          )}
        </div>
      )}
    </div>
  );
}

/** The margin it had, and the money made on one. */
function Makes({ line, one }: { line: LineDraft; one: number }) {
  const price = priceNow(line);
  if (!(one > 0) || !(price > 0)) return null;
  const makes = marginOf(price, one) ?? 0;
  const was = marginBefore(line);
  const profit = cents(price - one);
  return (
    <p className={`${styles.reading} ${styles.makes}`}>
      {was != null && otherMargin(was, makes) && (
        <span className={makes < was ? styles.up : styles.down}>
          {t("invForm.marginWas", { percent: percent(was) })}
        </span>
      )}
      {profit < 0
        ? <strong className={styles.loss}>{t("invForm.youLose", { amount: fmtMoney2(-profit) })}</strong>
        : <span>{t("item.profitOne")} <strong>{fmtMoney2(profit)}</strong></span>}
    </p>
  );
}

/** What becomes of a new price: whose it is, and when. */
function NewPrice({ line }: { line: LineDraft }): ReactNode {
  const { groupId, groupName } = line.book;
  const groups = usePriceGroups(hasNewPrice(line) && groupId != null);
  if (!hasNewPrice(line)) {
    // It has that price already, the others of its group may not.
    return isPriced(line) && groupId != null
      ? <span>{t("invForm.groupPrice", { group: groupName })}</span> : null;
  }
  const was = fmtMoney2(line.book.price ?? 0);
  const many = groups.data?.price_groups.find((g) => g.id === groupId)?.item_count ?? 0;
  return (
    <span>
      {groupId == null ? t("invForm.newPrice", { was })
        : many > 0 ? tn("invForm.newPriceGroup", many, fmtNumber, { was, group: groupName })
          : t("invForm.newPriceAll", { was, group: groupName })}
    </span>
  );
}
