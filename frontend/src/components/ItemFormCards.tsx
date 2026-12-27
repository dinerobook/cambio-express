import { useState, type ReactNode } from "react";

import {
  lookupScanCode, type Category, type PriceBookItem, type PriceGroup,
  type Vendor,
} from "../api/catalog";
import type { Department } from "../api/dayclose";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { taxText } from "../lib/departmentTypes";
import { goalOf, NO_COST, type Follows, type ItemDraft } from "../lib/itemForm";
import {
  cents, costFromCase, marginOf, priceForMargin, suggestedPrice,
} from "../lib/itemPrice";
import {
  Alert, AppLink, Button, Card, Checkbox, Disclosure, Field, InfoList,
  InfoRow, Input, MoneyInput, Section, Select,
} from "./ui";
import styles from "./ItemFormCards.module.css";
import { t, tn, useT, type MessageKey } from "../i18n";

// The item page's cards (routes/ItemPage.tsx): what the item is, what
// it costs and sells for, what the register does with it, and the
// figures at the side. The boxes a store uses every day stand open;
// the rest wait behind "More ... options".

export interface CardProps {
  d: ItemDraft;
  set: (change: Partial<ItemDraft>) => void;
}

/** A box that takes digits only (a count, a whole number). */
const digits = (text: string) => text.replace(/\D/g, "").slice(0, 7);

const pct = (n: number) => `${n.toFixed(2)}%`;

/** A picker with the button that adds a new row to its list. */
function Pick({
  label, value, onChange, rows, addLabel, onAdd, hint,
}: {
  label: string;
  value: string;
  onChange: (next: string) => void;
  rows: { id: number; name: string }[];
  addLabel: string;
  onAdd: () => void;
  hint?: ReactNode;
}) {
  return (
    <div className={styles.pick}>
      <Field label={label} hint={hint}>
        <Select value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{t("pb.noneOption")}</option>
          {rows.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
        </Select>
      </Field>
      <Button tone="secondary" className={styles.pickAdd} onClick={onAdd}>
        {addLabel}
      </Button>
    </div>
  );
}

// ── Item details ─────────────────────────────────────────────

export type AddingList = "category" | "group" | "vendor";

export function ItemDetailsCard({
  d, set, departments, categories, groups, vendors, isNew, onAdd,
}: CardProps & {
  departments: Department[] | undefined;
  categories: Category[];
  groups: PriceGroup[];
  vendors: Vendor[];
  isNew: boolean;
  onAdd: (list: AddingList) => void;
}) {
  useT(); // re-render on a language switch
  const noDepartments = departments != null && departments.length === 0;
  const group = groups.find((g) => String(g.id) === d.priceGroupId);
  return (
    <Card>
      <Section title={t("item.details")}>
        <div className={styles.grid}>
          <Field label={t("pb.itemName")} required style={{ gridColumn: "1 / -1" }}>
            <Input
              type="text" name="item-name" value={d.name} required maxLength={160}
              onChange={(e) => set({ name: e.target.value })}
            />
          </Field>
          <Field
            label={t("dept.colDepartment")}
            required={!noDepartments}
            hint={noDepartments ? (
              <>
                {t("item.noDepartments")}{" "}
                <AppLink to="/account/departments">{t("item.openDepartments")}</AppLink>
              </>
            ) : undefined}
          >
            <Select
              name="item-department" value={d.departmentId}
              required={!noDepartments}
              onChange={(e) => set({ departmentId: e.target.value })}
            >
              <option value="">{t("common.selectPlaceholder")}</option>
              {(departments ?? []).map((row) => (
                <option key={row.id} value={row.id}>{row.name}</option>
              ))}
            </Select>
          </Field>
          <Pick
            label={t("item.category")} value={d.categoryId}
            onChange={(categoryId) => set({ categoryId })}
            rows={categories}
            addLabel={t("itemList.addCategory")} onAdd={() => onAdd("category")}
          />
          <Pick
            label={t("item.priceGroup")} value={d.priceGroupId}
            onChange={(priceGroupId) => {
              // The items of a group cost the same: joining one takes
              // its price.
              const joined = groups.find((g) => String(g.id) === priceGroupId);
              set({
                priceGroupId,
                ...(joined?.price != null ? { price: joined.price } : {}),
              });
            }}
            rows={groups}
            addLabel={t("itemList.addGroup")} onAdd={() => onAdd("group")}
            hint={group?.price != null
              ? t("item.groupPriceIs", { price: fmtMoney2(group.price) })
              : undefined}
          />
          <Pick
            label={t("inv.colVendor")} value={d.vendorId}
            onChange={(vendorId) => set({ vendorId })}
            rows={vendors}
            addLabel={t("item.addVendor")} onAdd={() => onAdd("vendor")}
          />
        </div>
        <Disclosure summary={t("item.moreDetails")}>
          <div className={styles.grid}>
            {!isNew && (
              <Field label={t("posTx.colScanCode")} required>
                <Input
                  type="text" value={d.code} maxLength={30}
                  onChange={(e) => set({ code: e.target.value })}
                />
              </Field>
            )}
            <Field label={t("item.receiptName")}>
              <Input
                type="text" value={d.receiptName} maxLength={160}
                placeholder={t("item.receiptNameSame")}
                onChange={(e) => set({ receiptName: e.target.value })}
              />
            </Field>
            <Field label={t("item.size")}>
              <Input
                type="text" value={d.size} maxLength={40}
                placeholder={t("item.sizeExample")}
                onChange={(e) => set({ size: e.target.value })}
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
            <Field label={t("item.vendorNumber")}>
              <Input
                type="text" value={d.itemNumber} maxLength={40}
                onChange={(e) => set({ itemNumber: e.target.value })}
              />
            </Field>
            <PackOf d={d} set={set} />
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
  // The margin as typed, while typed: the price it makes is a whole
  // cent, so the real margin is a hair off and would jump under the
  // person's hands.
  const [marginTyped, setMarginTyped] = useState<number | null>(null);
  const units = Number(d.caseSize);
  const fromCase = costFromCase(units, d.caseCost, d.caseDiscount);
  const margin = marginOf(d.price, d.cost);
  const goal = goalOf(d);
  const suggested = suggestedPrice(d.cost, goal);
  const goalMet = margin != null && goal > 0 && margin >= goal;
  const rebateMargin = d.caseRebate > 0 && units > 0
    ? marginOf(d.price, Math.max(d.cost - d.caseRebate / units, 0)) : null;

  /** The case fills the cost of one, until a person typed another. */
  function setCase(change: Partial<ItemDraft>) {
    const next = { ...d, ...change };
    const cost = costFromCase(
      Number(next.caseSize), next.caseCost, next.caseDiscount,
    );
    const follows = d.cost === 0 || d.costFilled || d.cost === fromCase;
    set({ ...change, ...(cost != null && follows ? { cost } : {}) });
  }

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
              onChange={(e) => setCase({ caseSize: digits(e.target.value) })}
            />
          </Field>
          <MoneyInput
            label={t("pb.caseCost")} value={d.caseCost} fullWidth
            onChange={(caseCost) => setCase({ caseCost })}
          />
          <MoneyInput
            label={t("item.costOfOne")} value={d.cost} fullWidth
            onChange={(cost) => set({ cost })}
            hint={fromCase == null ? undefined
              : fromCase === d.cost ? t("item.costFilled") : (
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
          <Field label={t("posTx.colPrice")} required={!d.priceRequired}>
            <MoneyInput
              value={d.price} fullWidth required={!d.priceRequired}
              onChange={(price) => set({ price })}
            />
          </Field>
          <div onBlur={() => setMarginTyped(null)}>
            <MoneyInput
              label={t("item.margin")} prefix="%" fullWidth allowNegative
              value={marginTyped ?? Number((margin ?? 0).toFixed(2))}
              disabled={d.cost <= 0}
              hint={t(d.cost > 0 ? "item.marginHint" : "item.marginNeedsCost")}
              onChange={(next) => {
                setMarginTyped(next);
                const price = priceForMargin(d.cost, next);
                if (price != null) set({ price });
              }}
            />
          </div>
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
              onChange={(caseDiscount) => setCase({ caseDiscount })}
            />
            <MoneyInput
              label={t("item.caseRebate")} value={d.caseRebate} fullWidth
              hint={rebateMargin != null
                ? t("item.rebateMargin", { pct: pct(rebateMargin) })
                : t("item.rebateHint")}
              onChange={(caseRebate) => set({ caseRebate })}
            />
            <MoneyInput
              label={t("item.marginGoal")} prefix="%" fullWidth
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
  d, set, department,
}: CardProps & { department: Department | undefined }) {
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
            <LinkedItem d={d} set={set} />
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
  // What one single costs, to fill the pack's cost from.
  const [single, setSingle] = useState(0);
  const costOf = (units: string) => cents(single * Number(units));
  return (
    <>
      <ItemFinder
        label={t("item.packOf")} hint={t("item.packOfHint")} code={d.code}
        picked={d.packId == null ? null : d.packName}
        onPick={(item) => {
          setSingle(item.cost);
          set({
            packId: item.id, packName: item.name, stockMin: "",
            // The last item's cost and case are not this carton's.
            ...(d.costFilled ? NO_COST : {}),
          });
        }}
        onClear={() => {
          setSingle(0);
          set({
            packId: null, packName: "", packUnits: "",
            ...(d.costFilled ? { cost: 0 } : {}),
          });
        }}
      />
      {d.packId != null && (
        <Field label={t("item.packUnits")} required>
          <Input
            type="text" inputMode="numeric" name="item-pack-units" value={d.packUnits}
            placeholder={t("item.packUnitsExample")}
            onChange={(e) => {
              const packUnits = digits(e.target.value);
              set({
                packUnits,
                ...(single > 0 && (d.cost === 0 || d.costFilled)
                  ? { cost: costOf(packUnits), costFilled: true } : {}),
              });
            }}
          />
        </Field>
      )}
    </>
  );
}

/** A box that finds another item by its scan code. */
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

  async function find() {
    const typed = code.trim();
    if (!typed || busy) return;
    setBusy(true);
    setError(null);
    try {
      const { item } = await lookupScanCode(typed);
      if (item == null) setError(t("item.linkedMissing"));
      else if (item.pos_code === own.trim()) setError(t("item.linkedSelf"));
      else {
        onPick(item);
        setCode("");
      }
    } catch {
      setError(t("item.findFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Field label={label} error={error} hint={picked == null ? hint : undefined}>
      {picked != null ? (
        <span className="ds-input-row">
          <span>{picked}</span>
          <Button tone="secondary" onClick={onClear}>
            {t("item.linkedRemove")}
          </Button>
        </span>
      ) : (
        <span className="ds-input-row">
          <Input
            type="text" value={code} maxLength={30}
            placeholder={t("item.scanPlaceholder")}
            onChange={(e) => { setCode(e.target.value); setError(null); }}
            onKeyDown={(e) => {
              if (e.key !== "Enter") return;
              e.preventDefault(); // a scanner's Enter, not Save
              void find();
            }}
          />
          <Button
            tone="secondary" busy={busy} disabled={!code.trim()}
            onClick={() => { void find(); }}
          >
            {t("item.find")}
          </Button>
        </span>
      )}
    </Field>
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
          label={t("posTx.colPrice")} emphasis
          value={d.price > 0 ? money(d.price)
            : d.priceRequired ? t("item.atRegister") : "—"}
        />
        <InfoRow label={t("item.costOfOne")} money value={money(d.cost > 0 ? d.cost : null)} />
        <InfoRow label={t("item.profitOne")} money value={money(profit)} />
        <InfoRow label={t("item.marginShort")} mono value={margin == null ? "—" : pct(margin)} />
        <InfoRow
          label={t("item.profitCase")} money
          value={money(profit != null && units > 0 ? profit * units : null)}
        />
      </InfoList>
    </Card>
  );
}
