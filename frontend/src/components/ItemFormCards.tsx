import { useRef, useState, type ReactNode } from "react";

import {
  lookupScanCode, type Category, type PriceBookItem, type PriceGroup,
  type Vendor,
} from "../api/catalog";
import type { Department } from "../api/dayclose";
import { canDo } from "../lib/access";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { taxText } from "../lib/departmentTypes";
import { goalOf, type Follows, type ItemDraft } from "../lib/itemForm";
import { getDisplayTimezone } from "../lib/datetime";
import { costFromCase, marginOf, suggestedPrice } from "../lib/itemPrice";
import { FindItem } from "./FindItem";
import { MarginInput } from "./MarginInput";
import { PickOrAdd } from "./PickOrAdd";
import {
  Alert, AppLink, Button, Card, Checkbox, CopyButton, Disclosure, Field, InfoList,
  InfoRow, Input, MoneyInput, Section, Select,
} from "./ui";
import styles from "./ItemFormCards.module.css";
import { t, tn, useT, type MessageKey } from "../i18n";

// The cards of an item's form (ItemForm.tsx): what the item is, what
// it costs and sells for, what the register does with it, and the
// figures at the side. The boxes a store uses every day stand open;
// the rest wait behind "More ... options".

export interface CardProps {
  d: ItemDraft;
  set: (change: Partial<ItemDraft>) => void;
}
interface WithFinder extends CardProps {
  /** Another one for every item that is added with this form. */
  turn: number;
}

/** A box that takes digits only (a count, a whole number). */
const digits = (text: string) => text.replace(/\D/g, "").slice(0, 7);

const pct = (n: number) => `${n.toFixed(2)}%`;

// ── Item details ─────────────────────────────────────────────

export type AddingList = "category" | "group" | "vendor" | "department";

export function ItemDetailsCard({
  d, set, turn, departments, categories, groups, vendors, onAdd,
  onCode, onCodeDone, codeError, isNew,
}: WithFinder & {
  departments: Department[] | undefined;
  categories: Category[];
  groups: PriceGroup[];
  vendors: Vendor[];
  onAdd: (list: AddingList) => void;
  onCode: (code: string) => void;
  /** Left, or Enter in it (`onward`). */
  onCodeDone: (onward: boolean) => void;
  codeError: ReactNode;
  /** Not in the price book yet: its first count is asked here too. */
  isNew: boolean;
}) {
  useT(); // re-render on a language switch
  const noDepartments = departments != null && departments.length === 0;
  const group = groups.find((g) => String(g.id) === d.priceGroupId);
  return (
    <Card>
      <Section title={t("item.details")}>
        <div className={styles.grid}>
          <div className={`${styles.beside} ${styles.wide}`}>
            <Field label={t("item.upc")} required error={codeError}>
              <Input
                type="text" name="item-code" value={d.code} required maxLength={30}
                className="ds-mono" data-own-scan="always"
                autoComplete="off" autoCorrect="off" spellCheck={false}
                onFocus={(e) => e.currentTarget.select()}
                onChange={(e) => onCode(e.target.value)}
                onBlur={() => onCodeDone(false)}
                onKeyDown={(e) => {
                  if (e.key !== "Enter") return;
                  e.preventDefault(); // a scanner's Enter, not Save
                  e.currentTarget.select(); // the next scan replaces it
                  onCodeDone(true);
                }}
              />
            </Field>
            <CopyButton
              text={d.code} className={styles.button} disabled={!d.code}
              aria-label={t("item.copyUpc")}
            />
          </div>
          <Field label={t("pb.itemName")} required style={{ gridColumn: "1 / -1" }}>
            <Input
              type="text" name="item-name" value={d.name} required maxLength={160}
              onChange={(e) => set({ name: e.target.value })}
            />
          </Field>
          <PickOrAdd
            label={t("dept.colDepartment")} value={d.departmentId}
            name="item-department" required={!noDepartments}
            onChange={(departmentId) => set({ departmentId })}
            rows={departments ?? []}
            none={noDepartments ? t("pb.noneOption") : undefined} add={t("dept.add")}
            onAdd={canDo("departments.create") ? () => onAdd("department") : undefined}
            hint={!noDepartments ? undefined
              : t(canDo("departments.create") ? "item.noDepartments" : "item.departmentsByOthers")}
          />
          <PickOrAdd
            label={t("item.category")} value={d.categoryId}
            onChange={(categoryId) => set({ categoryId })}
            rows={categories}
            none={t("pb.noneOption")} add={t("itemList.addCategory")} onAdd={() => onAdd("category")}
          />
          <PickOrAdd
            label={t("item.priceGroup")} value={d.priceGroupId}
            onChange={(priceGroupId) => {
              // The items of a group sell at the same price: joining one
              // takes it.
              const joined = groups.find((g) => String(g.id) === priceGroupId);
              set({
                priceGroupId,
                ...(joined?.price != null ? { price: joined.price } : {}),
              });
            }}
            rows={groups}
            none={t("pb.noneOption")} add={t("itemList.addGroup")} onAdd={() => onAdd("group")}
            hint={group?.price != null
              ? t("item.groupPriceIs", { price: fmtMoney2(group.price) })
              : undefined}
          />
          <PickOrAdd
            label={t("inv.colVendor")} value={d.vendorId}
            onChange={(vendorId) => set({ vendorId })}
            rows={vendors}
            none={t("pb.noneOption")} add={t("pb.addVendor")} onAdd={() => onAdd("vendor")}
          />
          <Field label={t("item.vendorNumber")} hint={t("item.vendorNumberHint")}>
            <Input
              type="text" value={d.itemNumber} maxLength={40}
              onChange={(e) => set({ itemNumber: e.target.value })}
            />
          </Field>
          <Field label={t("item.size")}>
            <Input
              type="text" value={d.size} maxLength={40}
              placeholder={t("item.sizeExample")}
              onChange={(e) => set({ size: e.target.value })}
            />
          </Field>
          {isNew && d.packId == null && <InStockNow d={d} set={set} />}
        </div>
        <Disclosure summary={t("item.moreDetails")}>
          <div className={styles.grid}>
            <Field label={t("item.receiptName")}>
              <Input
                type="text" value={d.receiptName} maxLength={160}
                placeholder={t("item.receiptNameSame")}
                onChange={(e) => set({ receiptName: e.target.value })}
              />
            </Field>
            <Field label={t("item.unit")}>
              <Select
                value={d.unit}
                onChange={(e) => set({ unit: e.target.value as ItemDraft["unit"] })}
              >
                {(["each", "pound", "ounce", "gallon", "liter"] as const).map((u) => (
                  <option key={u} value={u}>{t(`item.unit.${u}`)}</option>
                ))}
              </Select>
            </Field>
            <PackOf key={turn} d={d} set={set} />
            {d.packId == null && (
              <Field label={t("item.stockMin")} hint={t("item.stockMinHint")}>
                <Input
                  type="text" inputMode="numeric" value={d.stockMin}
                  onChange={(e) => set({ stockMin: digits(e.target.value) })}
                />
              </Field>
            )}
          </div>
        </Disclosure>
      </Section>
    </Card>
  );
}

/** How many there are of a new item: its first count, taken with the
 *  same Save. A count and the register's sales are matched by the minute,
 *  so a store without a timezone picks that first. */
function InStockNow({ d, set }: CardProps) {
  const canCount = getDisplayTimezone() != null;
  return (
    <Field
      label={t("item.inStock")}
      hint={canCount ? t("item.inStockHint") : (
        <>
          {t("item.inStockTimezone")}{" "}
          <AppLink to="/settings/general">{t("count.timezoneSet")}</AppLink>
        </>
      )}
    >
      <Input
        type="text" inputMode="numeric" value={d.inStock} disabled={!canCount}
        onChange={(e) => set({ inStock: digits(e.target.value) })}
      />
    </Field>
  );
}

// ── Price details ────────────────────────────────────────────

export function PriceDetailsCard({
  d, set, savedPrice, group,
}: CardProps & {
  /** The price as saved; null on a new item. */
  savedPrice: number | null;
  /** The price group it is in, with how many items that has. */
  group: PriceGroup | undefined;
}) {
  useT(); // re-render on a language switch
  const units = Number(d.caseSize);
  const fromCase = costFromCase(units, d.caseCost, d.caseDiscount);
  const margin = marginOf(d.price, d.cost);
  const goal = goalOf(d);
  const suggested = suggestedPrice(d.cost, goal);
  const goalMet = margin != null && goal > 0 && margin >= goal;
  const rebateMargin = d.caseRebate > 0 && units > 0
    ? marginOf(d.price, Math.max(d.cost - d.caseRebate / units, 0)) : null;
  const others = group == null ? 0
    : group.item_count - (savedPrice != null ? 1 : 0);
  const groupMoves = group != null && others > 0 && group.price != null
    && d.price > 0 && d.price !== group.price;

  return (
    <Card>
      <Section title={t("item.priceDetails")}>
        <h3 className={styles.band}>{t("item.youPay")}</h3>
        <div className={styles.thirds}>
          <Field label={t("item.caseSize")}>
            <Input
              type="text" inputMode="numeric" value={d.caseSize}
              placeholder={t("item.caseSizeExample")}
              onChange={(e) => set({ caseSize: digits(e.target.value) })}
            />
          </Field>
          <MoneyInput
            label={t("pb.caseCost")} value={d.caseCost} fullWidth
            onChange={(caseCost) => set({ caseCost })}
          />
          <MoneyInput
            label={t("item.costOfOne")} value={d.cost} fullWidth
            onChange={(cost) => set({ cost })}
            hint={fromCase == null ? undefined : fromCase === d.cost ? (
              // The discount's own box waits behind "More price options".
              d.caseDiscount > 0
                ? t("item.costFilledLess", { amount: fmtMoney2(d.caseDiscount) })
                : t("item.costFilled")
            ) : (
              <>
                {t("item.costFromCase", { amount: fmtMoney2(fromCase) })}{" "}
                <Button
                  size="sm" tone="secondary"
                  onClick={() => set({ cost: fromCase })}
                >
                  {t("item.use")}
                </Button>
              </>
            )}
          />
        </div>
        <h3 className={styles.band}>{t("item.youCharge")}</h3>
        <div className={styles.thirds}>
          <Field label={t("item.retailPrice")} required={!d.priceRequired}>
            <MoneyInput
              value={d.price} fullWidth required={!d.priceRequired}
              onChange={(price) => set({ price })}
            />
          </Field>
          <MarginInput
            price={d.price} cost={d.cost} onPrice={(price) => set({ price })}
            hint={t("item.marginHint")}
          />
        </div>
        {groupMoves && group && (
          <Alert tone="warning">
            {tn("item.groupMoves", others, fmtNumber, { name: group.name })}
          </Alert>
        )}
        <Disclosure summary={t("item.morePrice")}>
          <div className={styles.thirds}>
            <MoneyInput
              label={t("pb.caseDiscount")} value={d.caseDiscount} fullWidth
              hint={t("item.discountHint")}
              onChange={(caseDiscount) => set({ caseDiscount })}
            />
            <MoneyInput
              label={t("item.caseRebate")} value={d.caseRebate} fullWidth
              hint={rebateMargin != null
                ? t("item.rebateMargin", { pct: pct(rebateMargin) })
                : t("item.rebateHint")}
              onChange={(caseRebate) => set({ caseRebate })}
            />
            <MoneyInput
              label={t("item.marginGoal")} prefix="" fullWidth
              value={Number.parseFloat(d.marginGoal) || 0}
              onChange={(n) => set({ marginGoal: n > 0 ? String(n) : "" })}
              error={Number.parseFloat(d.marginGoal) >= 100
                ? t("item.goalTooHigh") : undefined}
              hint={suggested == null ? t("item.goalHint")
                : goalMet ? t("item.goalMet") : (
                  <>
                    {t("item.goalPrice", { price: fmtMoney2(suggested) })}{" "}
                    <Button
                      size="sm" tone="secondary"
                      onClick={() => set({ price: suggested })}
                    >
                      {t("item.use")}
                    </Button>
                  </>
                )}
            />
          </div>
        </Disclosure>
      </Section>
    </Card>
  );
}

// ── POS details ──────────────────────────────────────────────

/** Yes / No for this item, or as its department has it. */
function FollowSelect({
  label, value, onChange, same, yes, no,
}: {
  label: string;
  value: Follows;
  onChange: (next: Follows) => void;
  same: string;
  yes: string;
  no: string;
}) {
  return (
    <Field label={label}>
      <Select value={value} onChange={(e) => onChange(e.target.value as Follows)}>
        <option value="">{same}</option>
        <option value="yes">{yes}</option>
        <option value="no">{no}</option>
      </Select>
    </Field>
  );
}

const AGES = ["18", "19", "21"];

export function PosDetailsCard({
  d, set, turn, department,
}: WithFinder & { department: Department | undefined }) {
  useT(); // re-render on a language switch
  /** "21+ (like Beer)", or plainly when no department is picked. */
  const same = (value: string | null) =>
    department == null ? t("item.likeDepartment")
      : value == null ? t("item.like", { name: department.name })
        : t("item.likeValue", { name: department.name, value });
  const yesNo = (b: boolean | null | undefined) =>
    b == null ? null : t(b ? "common.yes" : "common.no");
  const ageText = (n: number | null | undefined) =>
    n ? t("dept.agePlus", { age: n }) : t("item.noLimit");
  const ages = [...new Set([...AGES, ...(Number(d.minAge) > 0 ? [d.minAge] : [])])]
    .sort((a, b) => Number(a) - Number(b));
  return (
    <Card>
      <Section title={t("item.posDetails")} tip={t("item.posTip")}>
        <div className={styles.grid}>
          <FollowSelect
            label={t("pb.salesTax")} value={d.taxable}
            onChange={(taxable) => set({ taxable })}
            same={same(department ? taxText(department) : null)}
            yes={t("dept.taxable")} no={t("dept.nonTaxable")}
          />
          <Field label={t("item.minAge")}>
            <Select value={d.minAge} onChange={(e) => set({ minAge: e.target.value })}>
              <option value="">{same(department ? ageText(department.min_age) : null)}</option>
              <option value="0">{t("item.noLimit")}</option>
              {ages.map((a) => (
                <option key={a} value={a}>{t("dept.agePlus", { age: a })}</option>
              ))}
            </Select>
          </Field>
          <FollowSelect
            label={t("item.ebt")} value={d.ebt}
            onChange={(ebt) => set({ ebt })}
            same={same(yesNo(department?.is_ebt))}
            yes={t("common.yes")} no={t("common.no")}
          />
        </div>
        <Disclosure summary={t("item.morePos")}>
          <div className={styles.grid}>
            <FollowSelect
              label={t("item.discountable")} value={d.discountable}
              onChange={(discountable) => set({ discountable })}
              same={same(yesNo(department?.is_discountable))}
              yes={t("common.yes")} no={t("common.no")}
            />
            <Field label={t("dept.nacs")} tip={t("dept.nacsTip")}>
              <Input
                type="text" value={d.nacs} maxLength={10}
                placeholder={same(department?.nacs_code || null)}
                onChange={(e) => set({ nacs: e.target.value })}
              />
            </Field>
            <LinkedItem key={turn} d={d} set={set} />
            <MoneyInput
              label={t("item.returnPrice")} value={d.returnPrice} fullWidth
              hint={t("item.returnPriceHint")}
              onChange={(returnPrice) => set({ returnPrice })}
            />
          </div>
          <div className={styles.ticks}>
            {([
              ["forSale", "item.forSale", "item.forSaleTip"],
              ["priceRequired", "item.priceRequired", "item.priceRequiredTip"],
              ["quantityAllowed", "item.quantityAllowed", "item.quantityAllowedTip"],
              ["quantityRequired", "item.quantityRequired", "item.quantityRequiredTip"],
            ] as const satisfies readonly (readonly [keyof ItemDraft, MessageKey, MessageKey])[])
              .map(([key, label, tip]) => (
                <Checkbox
                  key={key}
                  checked={d[key] && (key !== "quantityRequired" || d.quantityAllowed)}
                  disabled={key === "quantityRequired" && !d.quantityAllowed}
                  onChange={(next) => set({ [key]: next })}
                >
                  {t(label)}
                  <span className={styles.tickNote}>{t(tip)}</span>
                </Checkbox>
              ))}
          </div>
        </Disclosure>
      </Section>
    </Card>
  );
}

/** The item the register sells together with this one (a bottle
 *  deposit). */
function LinkedItem({ d, set }: CardProps) {
  return (
    <ItemFinder
      label={t("item.linked")} hint={t("item.linkedHint")} code={d.code}
      picked={d.linkedId == null ? null : d.linkedName}
      onPick={(item) => set({ linkedId: item.id, linkedName: item.name })}
      onClear={() => set({ linkedId: null, linkedName: "" })}
    />
  );
}

/** A carton of single packs: which item, and how many of it. The two
 *  share one stock; each has its own code, price and margin. */
function PackOf({ d, set }: CardProps) {
  return (
    <>
      <ItemFinder
        label={t("item.packOf")} hint={t("item.packOfHint")} code={d.code}
        picked={d.packId == null ? null : d.packName}
        onPick={(item) => set({
          packId: item.id, packName: item.name, packCost: item.cost, stockMin: "",
        })}
        onClear={() => set({ packId: null, packName: "", packCost: 0, packUnits: "" })}
      />
      {d.packId != null && (
        <Field label={t("item.packUnits")} required>
          <Input
            type="text" inputMode="numeric" name="item-pack-units" value={d.packUnits}
            placeholder={t("item.packUnitsExample")}
            onChange={(e) => set({ packUnits: digits(e.target.value) })}
          />
        </Field>
      )}
    </>
  );
}

/** A box that finds another item, by its UPC or its name. */
function ItemFinder({ label, hint, code: own, picked, onPick, onClear }: {
  label: string;
  hint: string;
  /** This item's own code: it cannot be the other one. */
  code: string;
  /** The found item's name; null while none is picked. */
  picked: string | null;
  onPick: (item: PriceBookItem) => void;
  onClear: () => void;
}) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** The box; none any more once an item is picked, or the next item
   *  started: an answer that comes after that is nobody's. Nor is one
   *  that comes while the item is being saved: it is not on it. */
  const box = useRef<HTMLDivElement>(null);

  function take(item: PriceBookItem) {
    if (item.pos_code === own.trim()) return setError(t("item.linkedSelf"));
    onPick(item);
    setCode("");
  }

  async function find(typed: string) {
    setBusy(true);
    setError(null);
    try {
      const { item } = await lookupScanCode(typed, true);
      if (box.current == null || box.current.closest("[inert]")) return;
      if (item == null) setError(t("item.linkedMissing"));
      else take(item);
    } catch {
      setError(t("item.findFailed"));
    } finally {
      setBusy(false);
    }
  }

  if (picked != null) {
    return (
      <Field label={label}>
        <span className="ds-input-row">
          <span>{picked}</span>
          <Button tone="secondary" onClick={onClear}>
            {t("item.linkedRemove")}
          </Button>
        </span>
      </Field>
    );
  }
  return (
    <div ref={box} className={styles.beside}>
      <FindItem
        label={label} hint={hint} error={error} value={code} busy={busy}
        onChange={(next) => { setCode(next); setError(null); }}
        onPick={take} onCode={(typed) => { void find(typed); }}
        button={t("item.find")} className={styles.button}
      />
    </div>
  );
}

// ── The figures at the side ──────────────────────────────────

export function ItemSummary({ d }: { d: ItemDraft }) {
  useT(); // re-render on a language switch
  const profit = d.price > 0 && d.cost > 0 ? d.price - d.cost : null;
  const margin = marginOf(d.price, d.cost);
  const units = Number(d.caseSize);
  const money = (n: number | null) => (n == null ? "—" : fmtMoney2(n));
  return (
    <Card>
      <p className={styles.summaryName}>{d.name.trim() || t("item.newItem")}</p>
      <InfoList>
        <InfoRow
          label={t("item.retailPrice")} emphasis
          value={d.price > 0 ? money(d.price)
            : d.priceRequired ? t("item.atRegister") : "—"}
        />
        <InfoRow label={t("item.costOfOne")} money value={money(d.cost > 0 ? d.cost : null)} />
        <InfoRow label={t("item.profitOne")} money value={money(profit)} />
        <InfoRow label={t("item.margin")} mono value={margin == null ? "—" : pct(margin)} />
        <InfoRow
          label={t("item.profitCase")} money
          value={money(profit != null && units > 0 ? profit * units : null)}
        />
      </InfoList>
    </Card>
  );
}
