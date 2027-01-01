import { useState, type FormEvent, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  deleteCategory, deletePriceGroup, saveCategory, savePriceGroup,
  useCategories, usePriceGroups,
} from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import {
  LIST_WORDS, listPage, listPrice, type ItemListKind, type ItemListRow,
} from "../lib/itemLists";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Alert, Button, Card, ConfirmDelete, DataTable, Field, Input, Modal,
  ModalActions, MoneyInput, RowActions, useToast, type DataColumn,
} from "./ui";
import { t, tn, useT } from "../i18n";

// Categories and price groups: the popup that names one (from their
// tab, from its own page and from an item's form) and their Price book
// tab. One of them with its items is routes/ItemListPage.tsx.

/** Add or change one category or price group. */
export function ItemListModal({
  kind, open, existing, onClose, onDone,
}: {
  kind: ItemListKind;
  open: boolean;
  existing: ItemListRow | null;
  onClose: () => void;
  onDone: (row: ItemListRow) => void;
}) {
  useT(); // re-render on a language switch
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={existing
        ? t("pb.editRow", { name: existing.name }) : t(LIST_WORDS[kind].addTitle)}
    >
      {open && (
        <ItemListForm
          key={existing?.id ?? "new"}
          kind={kind}
          existing={existing}
          onClose={onClose}
          onDone={onDone}
        />
      )}
    </Modal>
  );
}

function ItemListForm({
  kind, existing, onClose, onDone,
}: {
  kind: ItemListKind;
  existing: ItemListRow | null;
  onClose: () => void;
  onDone: (row: ItemListRow) => void;
}) {
  const toast = useToast();
  const qc = useQueryClient();
  const [name, setName] = useState(existing?.name ?? "");
  // Only a group that has items has a price.
  const was = listPrice(existing);
  const [price, setPrice] = useState(was ?? 0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    e.stopPropagation(); // never the item's form behind the popup
    setBusy(true);
    setError(null);
    const rowId = existing?.id ?? null;
    try {
      const row = kind === "category"
        ? await saveCategory(rowId, { name: name.trim() })
        : await savePriceGroup(rowId, {
          name: name.trim(),
          ...(was != null && price > 0 && price !== was ? { price } : {}),
        });
      toast({ message: t("pb.itemSaved", { name: row.name }), tone: "success" });
      void qc.invalidateQueries({ queryKey: ["catalog"] });
      onDone(row);
    } catch (err) {
      setError(apiErrorMessage(err, t("pb.saveFailed")));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="ds-form">
      {error && <Alert tone="error">{error}</Alert>}
      <Field label={t(LIST_WORDS[kind].name)} required>
        <Input
          type="text" value={name} required maxLength={60} autoFocus
          onChange={(e) => setName(e.target.value)}
        />
      </Field>
      {was != null && (
        <MoneyInput
          label={t("itemList.groupPrice")}
          hint={tn("itemList.groupPriceHint", existing?.item_count ?? 0, fmtNumber)}
          value={price} onChange={setPrice} required fullWidth
        />
      )}
      <ModalActions>
        <Button tone="secondary" onClick={onClose}>{t("common.cancel")}</Button>
        <Button type="submit" busy={busy}>
          {existing ? t("common.saveChanges") : t(LIST_WORDS[kind].addTitle)}
        </Button>
      </ModalActions>
    </form>
  );
}

/** A Price book tab: the store's categories, or its price groups. */
export function ItemListTab({ kind, add, adding, onAdded }: {
  kind: ItemListKind;
  /** The page header's Add, for the empty list. */
  add: ReactNode;
  adding: boolean;
  onAdded: () => void;
}) {
  useT(); // re-render on a language switch
  const words = LIST_WORDS[kind];
  const qc = useQueryClient();
  const navigate = useNavigate();
  const categories = useCategories(kind === "category");
  const groups = usePriceGroups(kind === "group");
  const list = kind === "category" ? categories : groups;
  const rows: ItemListRow[] | undefined = kind === "category"
    ? categories.data?.categories : groups.data?.price_groups;
  const [deleting, setDeleting] = useState<ItemListRow | null>(null);
  // In the address: Back from a list finds them as they were.
  const found = useUrlFilterState({ q: "" }, {
    defaultSort: { key: "name", direction: "asc" },
  });

  const columns: DataColumn<ItemListRow>[] = [
    { key: "name", header: t(words.one), render: (r) => r.name, sortBy: (r) => r.name },
    {
      key: "items", header: t("pb.tabItems"), align: "right",
      sortBy: (r) => r.item_count, sortFirst: "desc",
      render: (r) => fmtNumber(r.item_count),
    },
    ...(kind === "group" ? [{
      key: "price", header: t("item.retailPrice"), align: "right" as const,
      sortBy: (r: ItemListRow) => listPrice(r) ?? -1,
      render: (r: ItemListRow) => {
        const price = listPrice(r);
        return price == null ? "—" : fmtMoney2(price);
      },
    }] : []),
    {
      key: "actions", header: "", label: "", align: "right",
      render: (r) => (
        <RowActions
          title={r.name}
          actions={[{
            label: t("common.delete"), tone: "danger", perm: "catalog.delete",
            onClick: () => setDeleting(r),
          }]}
        />
      ),
    },
  ];

  return (
    <>
      <Card>
        <DataTable
          columns={columns}
          rows={rows}
          rowKey={(r) => r.id}
          controls={found} sort={found.sort}
          onRowClick={(r) => navigate(listPage(kind, r.id))}
          rowLabel={(r) => t("itemList.open", { name: r.name })}
          isLoading={list.isLoading}
          isError={list.isError}
          error={list.error}
          errorMessage={t(words.loadFailed)}
          onRetry={() => { void list.refetch(); }}
          emptyTitle={t(words.none)}
          emptyBody={t(words.noneBody)}
          emptyCta={add}
        />
      </Card>
      <ItemListModal
        kind={kind}
        open={adding}
        existing={null}
        onClose={onAdded}
        onDone={(r) => navigate(listPage(kind, r.id))}
      />
      <ConfirmDelete
        item={deleting}
        title={(r) => t("dept.deleteTitle", { name: r.name })}
        message={() => t(words.deleteBody)}
        run={(r) => (kind === "category"
          ? deleteCategory(r.id) : deletePriceGroup(r.id))}
        done={(r) => t("dept.deleted", { name: r.name })}
        failed={t("itemList.deleteFailed")}
        onDone={() => { void qc.invalidateQueries({ queryKey: ["catalog"] }); }}
        onClose={() => setDeleting(null)}
      />
    </>
  );
}
