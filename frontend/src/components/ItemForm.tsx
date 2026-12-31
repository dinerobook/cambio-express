import { useEffect, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  useCategories, usePriceGroups, useVendors, type PriceBookItem,
} from "../api/catalog";
import { useDepartments } from "../api/dayclose";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import type { ItemFormState } from "../lib/useItemForm";
import { DepartmentModal } from "./DepartmentModal";
import {
  ItemDetailsCard, ItemSummary, PosDetailsCard, PriceDetailsCard,
  type AddingList,
} from "./ItemFormCards";
import { ItemListModal } from "./ItemLists";
import { VendorModal } from "./PriceBookForms";
import { Alert, Button, ConfirmDialog } from "./ui";
import styles from "./ItemForm.module.css";
import { t, tn, useT } from "../i18n";

/** The boxes of one item with its figures beside them, and the lists it
 *  picks from, each with its "+ Add". The item's page and the Add item
 *  popup are this form (its state: lib/useItemForm.ts), each with its
 *  own buttons under it (`children`). */
export function ItemForm({
  existing, form, label, onCode, onOpen, side, startAt, hidden, children,
}: {
  /** null: a new one. */
  existing: PriceBookItem | null;
  form: ItemFormState;
  /** What the form is about, for who cannot see it. */
  label: string;
  /** A key in the UPC box. */
  onCode: (code: string) => void;
  /** Opens the item that has the UPC typed here. */
  onOpen: (item: PriceBookItem) => void;
  /** More beside the form, under the figures. */
  side?: ReactNode;
  /** The box to go to; a new object goes there again. */
  startAt?: { box: string } | null;
  hidden?: boolean;
  children: ReactNode;
}) {
  useT(); // re-render on a language switch
  const qc = useQueryClient();
  const departments = useDepartments();
  const categories = useCategories();
  const groups = usePriceGroups();
  const vendors = useVendors();
  const [adding, setAdding] = useState<AddingList | null>(null);
  const {
    d, set, wrong, busy, error, groupAsk, box, focusBox, checkCode, onSubmit,
    saveGroup, leaveGroup,
  } = form;
  useEffect(() => { if (startAt) focusBox(startAt.box); }, [startAt, focusBox]);

  const department = departments.data?.departments
    .find((row) => String(row.id) === d.departmentId);
  const groupRows = groups.data?.price_groups ?? [];
  return (
    <>
      <form
        ref={box} onSubmit={onSubmit} className="ds-form ds-form--roomy"
        hidden={hidden} aria-label={label}
        inert={busy} // what changes now would not be on what is saved
      >
        <div className={styles.columns}>
          <div className={styles.cards}>
            <ItemDetailsCard
              d={d} set={set} turn={form.turn}
              onCode={onCode} onCodeDone={(onward) => { void checkCode(onward); }}
              codeError={wrong && (
                <>
                  {wrong.text}{" "}
                  {wrong.item && (
                    <Button size="sm" tone="secondary" onClick={() => onOpen(wrong.item!)}>
                      {t("itemList.open", { name: wrong.item.name })}
                    </Button>
                  )}
                </>
              )}
              departments={departments.data?.departments}
              categories={categories.data?.categories ?? []}
              groups={groupRows}
              vendors={vendors.data?.vendors ?? []}
              onAdd={setAdding} isNew={existing == null}
            />
            <PriceDetailsCard
              d={d} set={set}
              savedPrice={existing && String(existing.price_group_id) === d.priceGroupId
                ? existing.price : null}
              group={groupRows.find((g) => String(g.id) === d.priceGroupId)}
            />
            <PosDetailsCard d={d} set={set} turn={form.turn} department={department} />
          </div>
          <aside className={styles.side} aria-label={t("item.summary")}>
            <ItemSummary d={d} />
            {side}
          </aside>
        </div>
        {error && (
          <div data-save-error tabIndex={-1}>
            <Alert tone="error">{error}</Alert>
          </div>
        )}
        {children}
      </form>
      <ConfirmDialog
        open={groupAsk != null}
        title={t("item.groupTitle", { name: groupAsk?.group ?? "" })}
        message={tn("item.groupBody", groupAsk?.count ?? 0, fmtNumber, {
          price: fmtMoney2(d.price),
        })}
        confirmLabel={t("item.groupYes")}
        busy={busy}
        onConfirm={saveGroup}
        onCancel={leaveGroup}
      />
      <ItemListModal
        kind={adding === "group" ? "group" : "category"}
        open={adding === "category" || adding === "group"}
        existing={null}
        onClose={() => setAdding(null)}
        onDone={(row) => {
          set(adding === "group"
            ? { priceGroupId: String(row.id) } : { categoryId: String(row.id) });
          setAdding(null);
        }}
      />
      <VendorModal
        open={adding === "vendor"}
        existing={null}
        onClose={() => setAdding(null)}
        onDone={(vendor) => {
          set({ vendorId: String(vendor.id) });
          setAdding(null);
          void qc.invalidateQueries({ queryKey: ["catalog", "vendors"] });
        }}
      />
      <DepartmentModal
        open={adding === "department"}
        existing={null} prefill={null}
        departments={departments.data?.departments ?? []}
        onClose={() => setAdding(null)}
        onDone={(saved) => {
          set({ departmentId: String(saved.id) });
          setAdding(null);
          void qc.invalidateQueries({ queryKey: ["dayclose"] });
        }}
      />
    </>
  );
}
