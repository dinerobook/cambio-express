import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { changeListItems, useItems, type PriceBookItem } from "../api/catalog";
import { useDepartments } from "../api/dayclose";
import { apiErrorMessage } from "../lib/api";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import {
  listOf, listPrice, type ItemListKind, type ItemListRow,
} from "../lib/itemLists";
import { useDebouncedValue } from "../lib/useDebouncedValue";
import {
  Alert, Button, Checkbox, Field, Input, Modal, ModalActions, MoneyInput,
  Pager, Select, TableStates, useToast,
} from "./ui";
import styles from "./ItemPicker.module.css";
import { t, tn, useT } from "../i18n";

// "Choose items" for a category or a price group: the store's whole
// price book with a tick on what is in it. Tick to put one in, untick
// to take it out, any number at once; nothing changes until Save.
// (Square and Shopify fill a category the same way.)

export interface ItemPickerProps {
  kind: ItemListKind;
  row: ItemListRow;
  /** Ticked from the start (a scanned one that needs a price first). */
  ticked?: PriceBookItem;
  onClose: () => void;
  onNewItem: () => void;
}

/** Mounted while open, so it always starts from the list as it is. */
export function ItemPicker({
  kind, row, ticked, onClose, onNewItem,
}: ItemPickerProps) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const qc = useQueryClient();
  const departments = useDepartments();
  const [typed, setTyped] = useState("");
  const [departmentId, setDepartment] = useState("");
  const [page, setPage] = useState(1);
  // One letter would match half the book (the app's search rule).
  const settled = useDebouncedValue(typed.trim());
  const q = settled.length >= 2 ? settled : "";
  const items = useItems({ q, departmentId, vendorId: "", page });

  // Only what differs from how it is saved, kept while the search and
  // the page change.
  const [changed, setChanged] = useState<ReadonlyMap<number, PriceBookItem>>(
    () => new Map(ticked ? [[ticked.id, ticked]] : []),
  );
  const [typedPrice, setTypedPrice] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isIn = (item: PriceBookItem) => listOf(kind, item).id === row.id;
  const isOn = (item: PriceBookItem) => isIn(item) !== changed.has(item.id);
  function tick(which: PriceBookItem[], on: boolean) {
    setChanged((cur) => {
      const next = new Map(cur);
      for (const item of which) {
        if (isIn(item) === on) next.delete(item.id);
        else next.set(item.id, item);
      }
      return next;
    });
  }

  const add = [...changed.values()].filter((item) => !isIn(item));
  const remove = [...changed.values()].filter(isIn);
  // A group with no item has no price yet: the new ones bring it when
  // they agree, else the person types it.
  const groupPrice = listPrice(row) || null;
  const asksPrice = kind === "group" && groupPrice == null;
  const shared = add.every((item) => item.price === add[0].price)
    ? add[0]?.price ?? 0 : 0;
  const price = groupPrice ?? typedPrice ?? shared;
  const newPrice = kind === "group" && price > 0 ? price : null;

  const rows = items.data?.rows ?? [];
  const allOn = rows.length > 0 && rows.every(isOn);

  async function save() {
    if (asksPrice && add.length > 0 && !(price > 0)) {
      setError(t("itemList.priceNeeded"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await changeListItems(kind, row.id, {
        add: add.map((item) => item.id),
        remove: remove.map((item) => item.id),
        ...(asksPrice && price > 0 ? { price } : {}),
      });
      toast({ message: t("pb.itemSaved", { name: row.name }), tone: "success" });
      void qc.invalidateQueries({ queryKey: ["catalog"] });
      onClose();
    } catch (err) {
      setError(apiErrorMessage(err, t("pb.saveFailed")));
      setBusy(false);
    }
  }

  return (
    <Modal
      open size="lg" onClose={onClose} disabled={busy}
      closeOnBackdrop={changed.size === 0}
      title={t("itemList.chooseFor", { name: row.name })}
      actions={(
        <ModalActions>
          <span className={styles.count} role="status">
            {[
              add.length > 0 && tn("itemList.toAdd", add.length, fmtNumber),
              remove.length > 0 && tn("itemList.toRemove", remove.length, fmtNumber),
            ].filter(Boolean).join(" · ") || t("itemList.tickHint")}
          </span>
          <Button tone="secondary" disabled={busy} onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            busy={busy} disabled={changed.size === 0}
            onClick={() => { void save(); }}
          >
            {t("common.save")}
          </Button>
        </ModalActions>
      )}
    >
      <div className={styles.stack}>
        <div className={`ds-filter-bar ${styles.top}`}>
          <Field label={t("posTx.search")}>
            <Input
              type="search" value={typed} placeholder={t("pb.searchPlaceholder")}
              onChange={(e) => { setTyped(e.target.value); setPage(1); }}
            />
          </Field>
          <Field label={t("dept.colDepartment")}>
            <Select
              value={departmentId}
              onChange={(e) => { setDepartment(e.target.value); setPage(1); }}
            >
              <option value="">{t("pb.all")}</option>
              {(departments.data?.departments ?? []).map((d) => (
                <option key={d.id} value={d.id}>{d.name}</option>
              ))}
            </Select>
          </Field>
          {asksPrice && (
            <MoneyInput
              label={t("itemList.groupPrice")} required fullWidth
              value={price} onChange={(next) => { setTypedPrice(next); setError(null); }}
            />
          )}
        </div>
        {error && <Alert tone="error">{error}</Alert>}
        {rows.length === 0 ? (
          <TableStates
            isLoading={items.isLoading}
            isError={items.isError}
            error={items.error}
            isEmpty={items.data != null}
            onRetry={() => { void items.refetch(); }}
            errorMessage={t("pb.loadFailed")}
            emptyTitle={t(q || departmentId ? "pb.noMatch" : "pb.none")}
            emptyBody={(
              <Button tone="secondary" onClick={onNewItem}>
                {t("itemList.newItem")}
              </Button>
            )}
            cols={3}
          />
        ) : (
          <div>
            <div className={styles.all}>
              <Checkbox checked={allOn} onChange={(on) => tick(rows, on)}>
                {tn("itemList.tickAll", rows.length, fmtNumber)}
              </Checkbox>
            </div>
            <ul className={styles.list}>
              {rows.map((item) => (
                <PickRow
                  key={item.id} item={item} on={isOn(item)}
                  other={isIn(item) ? "" : listOf(kind, item).name}
                  newPrice={isOn(item) ? newPrice : null}
                  onChange={(on) => tick([item], on)}
                />
              ))}
            </ul>
            {items.data && (
              <Pager
                page={items.data.page} totalPages={items.data.total_pages}
                total={items.data.total} pageRows={rows.length} onPage={setPage}
              />
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}

/** One item: the whole row ticks it. */
function PickRow({ item, on, other, newPrice, onChange }: {
  item: PriceBookItem;
  on: boolean;
  /** The other list of the kind it is in; ticking it moves it here. */
  other: string;
  /** What the group will charge for it. */
  newPrice: number | null;
  onChange: (on: boolean) => void;
}) {
  const moves = newPrice != null && newPrice !== item.price;
  return (
    <li className={on ? `${styles.item} ${styles.on}` : styles.item}>
      <Checkbox checked={on} onChange={onChange} style={{ width: "100%" }}>
        <span className={styles.words}>
          <span className={styles.name}>{item.name}</span>
          <span className={styles.sub}>
            <span className="ds-mono">{item.pos_code}</span>
            {item.department_name && ` · ${item.department_name}`}
          </span>
          {other && (
            <span className={styles.other}>
              {t(on ? "itemList.movesFrom" : "itemList.inOther", { name: other })}
            </span>
          )}
        </span>
        <span className={styles.price}>
          {moves && <s>{fmtMoney2(item.price)}</s>}
          {fmtMoney2(moves ? newPrice : item.price)}
        </span>
      </Checkbox>
    </li>
  );
}
