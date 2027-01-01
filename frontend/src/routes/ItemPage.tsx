import { useRef, useState } from "react";
import {
  useLocation, useNavigate, useParams, useSearchParams,
} from "react-router-dom";

import {
  updateItem, useItem, useItemChanges, type ItemChange, type PriceBookItem,
} from "../api/catalog";
import { hasPermission } from "../lib/permissions";
import { apiErrorMessage } from "../lib/api";
import { REGISTER_CLOCK, formatTimestamp } from "../lib/datetime";
import type { FindNotice, NewItemStart } from "../lib/findItem";
import { fmtMoney2 } from "../lib/formatters";
import { changesOf, draftOf, type ItemArrival } from "../lib/itemForm";
import { marginOf } from "../lib/itemPrice";
import { leftAt } from "../lib/places";
import { useItemForm } from "../lib/useItemForm";
import { AddItemModal } from "../components/AddItemModal";
import { ItemForm } from "../components/ItemForm";
import { ItemPurchases } from "../components/ItemPurchases";
import { ItemStockCard } from "../components/ItemStockCard";
import { PageCrumbs } from "../components/PageCrumbs";
import { PageState } from "../components/PageState";
import { ScanBox, ScanNotice } from "../components/ScanBox";
import {
  Button, Card, DataTable, ErrorState, FormActions, PageHeader, PageShell,
  PageSkeleton, TabsBar, TabsButton, type DataColumn,
} from "../components/ui";
import { t, useT, type MessageKey } from "../i18n";

// /app/price-book/:id — one item of the price book (owner, 2026-12-25);
// a new one is added in a popup (components/AddItemModal.tsx). The box on
// top only finds (owner, 2026-12-28): an item the store has opens with
// everything filled in, a UPC it does not have is offered as a new item.
// The boxes are Gilbarco's Item Maintenance plus what the store pays
// (api/Modules/Catalog/CLAUDE.md); nothing else is asked.

const LIST = "/price-book";
const TABS = ["item", "purchases", "history"] as const;
type Tab = (typeof TABS)[number];
const TAB_WORDS = {
  item: "item.title", purchases: "bought.tab", history: "item.history",
} as const satisfies Record<Tab, MessageKey>;

export default function ItemPage() {
  useT(); // re-render on a language switch
  const itemId = Number(useParams().id);
  const { state } = useLocation();
  const item = useItem(itemId);

  if (!item.data) {
    if (!item.isError) return <PageSkeleton />;
    return (
      <PageState current={t("item.title")} title={t("item.title")}>
        <ErrorState
          message={apiErrorMessage(item.error, t("item.loadFailed"))}
          onRetry={() => { void item.refetch(); }}
        />
      </PageState>
    );
  }
  // A later refresh that failed takes no half-typed item away.
  return (
    <EditItem
      key={itemId} item={item.data.item} arrived={(state ?? {}) as ItemArrival}
    />
  );
}

function EditItem({ item, arrived }: { item: PriceBookItem; arrived: ItemArrival }) {
  const navigate = useNavigate();
  const [search, setSearch] = useSearchParams();
  // Back to the category or price group it was opened from.
  const { back } = arrived;
  // What the store pays its vendors is behind the Purchases box.
  const tabs = TABS.filter(
    (name) => name !== "purchases" || hasPermission("purchases", "read"),
  );
  const tab: Tab = tabs.find((name) => name === search.get("tab")) ?? "item";

  // The box on top, and what the last find said.
  const [typed, setTyped] = useState("");
  const [notice, setNotice] = useState<FindNotice | null>(
    () => (arrived.found ? { tone: "info", text: t("item.scanHere") } : null));

  const [opened, setOpened] = useState(() => draftOf(item));
  const f = useItemForm({
    existing: item, opened, unsaved: t("item.unsaved"),
    send: (d, wholeGroup) => updateItem(item.id, changesOf(d, opened, wholeGroup)),
    onSaved: (_again, saved) => {
      if (f.asked.current) { // not under a scan that has no answer yet
        setOpened(saved);
        f.markSaved();
        return true;
      }
      f.guard.proceed(() => navigate(leftAt(back ?? LIST)));
      return false;
    },
    onFound: ({ code }, found, failed) => {
      f.forget();
      setTyped("");
      if (found?.item) pick(found.item);
      else if (!found || found.kind === "invalid") {
        setTyped(code);
        setNotice({ tone: "error", text: found ? t("item.scanBad") : failed });
      } else {
        setNotice({
          tone: "warning", start: { scan: found },
          text: t("itemList.notInBook", { code }),
        });
      }
    },
  });
  const { latest, guard } = f;

  const [adding, setAdding] = useState<NewItemStart | null>(null);
  const scanBox = useRef<HTMLDivElement>(null);

  const openItem = (other: PriceBookItem) => guard.confirmLeave(() => navigate(
    `${LIST}/${other.id}`, { state: { back, found: true } satisfies ItemArrival },
  ));

  /** The item of the list, or the one that has the UPC. */
  function pick(found: PriceBookItem) {
    setTyped("");
    if (found.id === item.id) {
      setNotice({ tone: "info", text: t("item.scanHere") });
    } else openItem(found);
  }

  /** "Add it as a new item", over this one, which stays as it is. */
  function addNew(start: NewItemStart) {
    setTyped("");
    setNotice(null);
    setAdding(start);
  }

  return (
    <PageShell>
      <PageCrumbs current={item.name} />
      <PageHeader
        title={item.name}
        subtitle={(
          <>{t("item.upc")} <span className="ds-mono">{item.pos_code}</span></>
        )}
      />
      <Card>
        {/* While the item is being saved only a scan is heard. */}
        <div inert={f.busy}>
          <ScanBox
            ref={scanBox} value={typed} onChange={setTyped} busy={f.finding}
            onPick={pick} onNew={addNew}
            onCode={(code, byHand) => {
              setNotice(null);
              void f.ask({ code, byHand });
            }}
            onScanStart={() => { const was = latest.current; return () => f.setDraft(was); }}
            button={t("item.find")}
          />
          {notice && <ScanNotice notice={notice} onNew={addNew} />}
        </div>
      </Card>
      <TabsBar>
        {tabs.map((name) => (
          <TabsButton
            key={name} active={tab === name}
            onClick={() => setSearch(
              name === "item" ? {} : { tab: name },
              { replace: true, state: arrived },
            )}
          >
            {t(TAB_WORDS[name])}
          </TabsButton>
        ))}
      </TabsBar>
      {tab === "purchases" && <ItemPurchases itemId={item.id} />}
      {tab === "history" && <PriceHistory itemId={item.id} />}
      <ItemForm
        existing={item} form={f} label={item.name} hidden={tab !== "item"}
        onCode={(code) => { setNotice(null); f.set({ code }); }} onOpen={openItem}
        side={<ItemStockCard itemId={item.id} />}
      >
        <FormActions guard={guard} sticky>
          <Button
            tone="secondary"
            onClick={() => guard.confirmLeave(() => navigate(leftAt(back ?? LIST)))}
          >
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={f.busy}>{t("common.saveChanges")}</Button>
        </FormActions>
      </ItemForm>
      {adding && (
        <AddItemModal
          start={adding} back={back} onClose={() => setAdding(null)}
          focusAfter={() => scanBox.current?.querySelector("input") ?? null}
        />
      )}
    </PageShell>
  );
}

/** Every price and cost the item had, newest first. */
function PriceHistory({ itemId }: { itemId: number }) {
  useT(); // re-render on a language switch
  const [page, setPage] = useState(1);
  const changes = useItemChanges(itemId, page);
  const columns: DataColumn<ItemChange>[] = [
    {
      key: "date", header: t("item.colDate"),
      render: (c) => (c.sold_at
        ? formatTimestamp(c.sold_at, REGISTER_CLOCK)
        : formatTimestamp(c.changed_at)),
    },
    {
      key: "cost", header: t("item.costOfOne"), align: "right",
      render: (c) => (c.cost > 0 ? fmtMoney2(c.cost) : "—"),
    },
    {
      key: "price", header: t("item.retailPrice"), align: "right",
      render: (c) => fmtMoney2(c.price),
    },
    {
      key: "margin", header: t("item.margin"), align: "right",
      render: (c) => {
        const margin = marginOf(c.price, c.cost);
        return margin == null ? "—" : `${margin.toFixed(2)}%`;
      },
    },
    { key: "who", header: t("item.colWho"), render: (c) => c.user_name || "—" },
    { key: "where", header: t("item.colWhere"), render: (c) => t(`item.from.${c.source}`) },
  ];
  return (
    <Card>
      <DataTable
        columns={columns}
        rows={changes.data?.rows}
        rowKey={(c) => c.id}
        isLoading={changes.isLoading}
        isError={changes.isError}
        error={changes.error}
        errorMessage={t("item.historyFailed")}
        onRetry={() => { void changes.refetch(); }}
        emptyTitle={t("item.noHistory")}
        page={changes.data && {
          page: changes.data.page, totalPages: changes.data.total_pages,
          total: changes.data.total, onPage: setPage,
        }}
      />
    </Card>
  );
}
