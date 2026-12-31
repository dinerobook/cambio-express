import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  changeListItems, lookupScanCode, useCategories, useItems, usePriceGroups,
  type PriceBookItem,
} from "../api/catalog";
import { ApiError, apiErrorMessage } from "../lib/api";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import type { FindNotice, NewItemStart } from "../lib/findItem";
import type { ItemArrival } from "../lib/itemForm";
import {
  boxesOf, LIST_WORDS, listOf, listPage, listPrice, listTab,
  type ItemListKind, type ItemListRow,
} from "../lib/itemLists";
import { marginOf } from "../lib/itemPrice";
import { hasPermission } from "../lib/permissions";
import { useInTurn } from "../lib/useInTurn";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { AddItemModal } from "../components/AddItemModal";
import { ItemListModal } from "../components/ItemLists";
import { ItemPicker } from "../components/ItemPicker";
import { PageCrumbs } from "../components/PageCrumbs";
import { ScanBox, ScanNotice } from "../components/ScanBox";
import {
  Button, Card, DataTable, ErrorState, Field, Input, PageHeader,
  PageShell, PageSkeleton, RowActions, useToast, type DataColumn,
} from "../components/ui";
import styles from "./ItemListPage.module.css";
import { t, tn, useT } from "../i18n";

// /app/price-book/categories/:id and /price-book/groups/:id: one
// category or price group with its items (owner, 2026-12-25: "wahi per
// reh kar items add ... aur wahi per dekh sakte"). Scan one in, tick
// many in, take one out, and see what is in it, all without leaving.

const EDIT = "catalog.update";

export default function ItemListPage({ kind }: { kind: ItemListKind }) {
  useT(); // re-render on a language switch
  const id = Number(useParams().id);
  const categories = useCategories(kind === "category");
  const groups = usePriceGroups(kind === "group");
  const list = kind === "category" ? categories : groups;
  const rows: ItemListRow[] | undefined = kind === "category"
    ? categories.data?.categories : groups.data?.price_groups;
  const row = rows?.find((r) => r.id === id);
  const words = LIST_WORDS[kind];
  const trail = [{ label: t(words.tab), to: listTab(kind) }];

  if (row) {
    return (
      <PageShell>
        <PageCrumbs via={trail} current={row.name} />
        <ItemsOfList key={row.id} kind={kind} row={row} />
      </PageShell>
    );
  }
  // One made a moment ago is not in the list the tab had read.
  if (list.isFetching) return <PageSkeleton />;
  return (
    <PageShell>
      <PageCrumbs via={trail} />
      <ErrorState
        message={list.isError
          ? apiErrorMessage(list.error, t(words.loadFailed)) : t(words.gone)}
        onRetry={() => { void list.refetch(); }}
      />
    </PageShell>
  );
}

function ItemsOfList({ kind, row }: { kind: ItemListKind; row: ItemListRow }) {
  const navigate = useNavigate();
  const toast = useToast();
  const qc = useQueryClient();
  const inTurn = useInTurn();
  const canManage = hasPermission("catalog", "update");
  const words = LIST_WORDS[kind];
  const price = listPrice(row);

  const filters = useUrlFilterState({ q: "" }, {
    pageSizeKey: "price-book",
    defaultSort: { key: "name", direction: "asc" },
  });
  const items = useItems({
    q: filters.params.q, departmentId: "", vendorId: "",
    ...(kind === "category"
      ? { categoryId: String(row.id) } : { priceGroupId: String(row.id) }),
    sort: filters.sort?.key, dir: filters.sort?.direction,
    page: filters.page, perPage: filters.perPage,
  });

  const [code, setCode] = useState("");
  const [notice, setNotice] = useState<FindNotice | null>(null);
  const [changing, setChanging] = useState(false);
  const [choosing, setChoosing] = useState<{ ticked?: PriceBookItem } | null>(null);
  const [adding, setAdding] = useState<NewItemStart | null>(null);
  const [leaving, setLeaving] = useState<number | null>(null);
  const scanRow = useRef<HTMLDivElement>(null);
  const startsEmpty = useRef(row.item_count === 0);
  useEffect(() => {
    if (startsEmpty.current) scanRow.current?.querySelector("input")?.focus();
  }, []);

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["catalog"] });
  }

  function newItem(start: NewItemStart = {}) {
    setCode("");
    setNotice(null);
    setAdding(start);
  }

  /** The box empties at once, so the next one can be scanned while the
   *  last is on its way; they go in one after another. */
  function scanned(wanted: string, byHand: boolean, picked: PriceBookItem | null = null) {
    setCode("");
    scanRow.current?.querySelector("input")?.focus();
    void inTurn(() => putIn(wanted, byHand, picked));
  }

  async function putIn(wanted: string, byHand: boolean, picked: PriceBookItem | null) {
    let item = picked;
    try {
      if (!item) {
        const found = await lookupScanCode(wanted, byHand);
        item = found.item;
        if (!item) {
          setNotice(found.kind === "invalid"
            ? { tone: "error", text: `${wanted}: ${t("item.scanBad")}` }
            : {
              tone: "warning", start: { scan: found },
              text: t("itemList.notInBook", { code: wanted }),
            });
          return;
        }
      }
      const was = listOf(kind, item);
      if (was.id === row.id) {
        setNotice({
          tone: "info", text: t("itemList.already", { name: item.name }),
        });
        return;
      }
      const after = await changeListItems(kind, row.id, { add: [item.id] });
      const now = listPrice(after);
      setNotice({
        tone: "success",
        text: [
          was.name
            ? t("itemList.moved", { name: item.name, from: was.name })
            : t("itemList.added", { name: item.name }),
          now != null && now !== item.price && t("itemList.newPrice", {
            old: fmtMoney2(item.price), price: fmtMoney2(now),
          }),
        ].filter(Boolean).join(" "),
      });
      refresh();
    } catch (err) {
      // The first item of a price group, with no price of its own.
      if (item && err instanceof ApiError && err.status === 409) {
        setNotice(null);
        setChoosing({ ticked: item });
        return;
      }
      setNotice({
        tone: "error",
        text: `${wanted}: ${apiErrorMessage(err, t("pb.saveFailed"))}`,
      });
    }
  }

  async function takeOut(item: PriceBookItem) {
    setLeaving(item.id);
    try {
      await changeListItems(kind, row.id, { remove: [item.id] });
      setNotice(null);
      toast({
        message: t("itemList.takenOut", { name: item.name, list: row.name }),
        tone: "success",
      });
      refresh();
    } catch (err) {
      toast({ message: apiErrorMessage(err, t("pb.saveFailed")), tone: "error" });
    }
    setLeaving(null);
  }

  const columns: DataColumn<PriceBookItem>[] = [
    {
      key: "code", header: t("item.upc"), sortKey: "code",
      render: (i) => <span className="ds-mono">{i.pos_code}</span>,
    },
    { key: "name", header: t("posTx.colItem"), sortKey: "name", render: (i) => i.name },
    {
      key: "department", header: t("dept.colDepartment"),
      render: (i) => i.department_name || "—",
    },
    {
      key: "cost", header: t("item.costOfOne"), align: "right", sortKey: "cost",
      sortFirst: "desc",
      render: (i) => (i.cost > 0 ? fmtMoney2(i.cost) : "—"),
    },
    {
      key: "price", header: t("item.retailPrice"), align: "right",
      sortKey: "price", sortFirst: "desc", render: (i) => fmtMoney2(i.price),
    },
    {
      key: "margin", header: t("item.margin"), align: "right",
      render: (i) => {
        const margin = marginOf(i.price, i.cost);
        return margin == null ? "—" : `${margin.toFixed(2)}%`;
      },
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (i) => (
        <RowActions
          title={i.name}
          actions={[{
            label: t("itemList.takeOut"), perm: EDIT,
            disabled: leaving === i.id, onClick: () => { void takeOut(i); },
          }]}
        />
      ),
    },
  ];
  const data = items.data;

  return (
    <>
      <PageHeader
        title={row.name} tip={t(words.tip)}
        subtitle={(
          <span className={styles.facts}>
            {tn("itemList.count", row.item_count, fmtNumber)}
            {price != null && ` · ${t("itemList.each", { price: fmtMoney2(price) })}`}
          </span>
        )}
        actions={(
          <Button
            tone="secondary" perm={EDIT} onClick={() => setChanging(true)}
          >
            {t(kind === "group" && price == null
              ? "itemList.changeName" : words.change)}
          </Button>
        )}
      />
      {canManage && (
        <Card>
          <ScanBox
            ref={scanRow} value={code} onChange={setCode}
            onPick={(item) => scanned(item.pos_code, true, item)} onCode={scanned}
            onNew={newItem} button={t("itemList.addScanned")}
          >
            <div className={styles.ways}>
              <Button size="lg" onClick={() => setChoosing({})}>
                {t("itemList.choose")}
              </Button>
              <Button size="lg" tone="secondary" onClick={() => newItem()}>
                {t("itemList.newItem")}
              </Button>
            </div>
          </ScanBox>
          {notice && <ScanNotice notice={notice} onNew={newItem} />}
        </Card>
      )}
      <Card>
        <DataTable
          toolbar={(row.item_count > 0 || filters.params.q) && (
            <Field label={t("posTx.search")}>
              <Input
                type="search" placeholder={t("pb.searchPlaceholder")}
                value={filters.draft.q ?? filters.params.q}
                onChange={(e) => filters.debounced("q", e.target.value)}
              />
            </Field>
          )}
          columns={columns}
          rows={data?.rows}
          rowKey={(i) => i.id}
          onRowClick={canManage ? (i) => navigate(`/price-book/${i.id}`, {
            state: { back: listPage(kind, row.id) } satisfies ItemArrival,
          }) : undefined}
          rowLabel={(i) => t("pb.editRow", { name: i.name })}
          isLoading={items.isLoading}
          isError={items.isError}
          error={items.error}
          errorMessage={t("pb.loadFailed")}
          onRetry={() => { void items.refetch(); }}
          emptyTitle={t(filters.params.q ? "pb.noMatch" : "itemList.empty")}
          emptyBody={canManage && !filters.params.q
            ? t("itemList.emptyBody") : undefined}
          sort={filters.sort}
          page={data && {
            page: data.page, totalPages: data.total_pages, total: data.total,
            onPage: filters.setPage,
            perPage: filters.perPage, onPerPage: filters.setPerPage,
          }}
        />
      </Card>
      <ItemListModal
        kind={kind} open={changing} existing={row}
        onClose={() => setChanging(false)} onDone={() => setChanging(false)}
      />
      {choosing && (
        <ItemPicker
          kind={kind} row={row} ticked={choosing.ticked}
          onClose={() => setChoosing(null)} onNewItem={() => newItem()}
        />
      )}
      {adding && (
        <AddItemModal
          start={adding} boxes={boxesOf(kind, row)} back={listPage(kind, row.id)}
          onClose={() => setAdding(null)}
          focusAfter={choosing ? undefined
            : () => scanRow.current?.querySelector("input") ?? null}
        />
      )}
    </>
  );
}
