import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  useLocation, useNavigate, useParams, useSearchParams,
} from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  createItem, groupPriceQuestion, lookupScanCode, updateItem, useCategories,
  useItem, useItemChanges, usePriceGroups, useVendors,
  type ItemChange, type PriceBookItem, type ScanLookup,
} from "../api/catalog";
import { useDepartments } from "../api/dayclose";
import { hasPermission } from "../lib/permissions";
import { apiErrorMessage } from "../lib/api";
import { REGISTER_CLOCK, formatTimestamp } from "../lib/datetime";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import {
  bodyOf, changesOf, draftOf, EMPTY_ITEM, repeatOf, withChange, type ItemArrival,
  type ItemDraft,
} from "../lib/itemForm";
import { marginOf } from "../lib/itemPrice";
import { showFirstError } from "../lib/showFirstError";
import { useDirtyBaseline, useUnsavedGuard } from "../lib/useUnsavedGuard";
import {
  ItemDetailsCard, ItemSummary, PosDetailsCard, PriceDetailsCard,
  type AddingList,
} from "../components/ItemFormCards";
import { DepartmentModal } from "../components/DepartmentModal";
import { ItemListModal } from "../components/ItemLists";
import { ItemPurchases } from "../components/ItemPurchases";
import { ItemStockCard } from "../components/ItemStockCard";
import { PageCrumbs } from "../components/PageCrumbs";
import { VendorModal } from "../components/PriceBookForms";
import { ScanBox } from "../components/ScanBox";
import {
  Alert, Button, Card, Checkbox, ConfirmDialog, DataTable, ErrorState,
  FormActions, PageHeader, PageShell, PageSkeleton, TabsBar,
  TabsButton, useToast, type AlertTone, type DataColumn,
} from "../components/ui";
import styles from "./ItemPage.module.css";
import { t, tn, useT, type MessageKey } from "../i18n";

// /app/price-book/new and /price-book/:id — one item of the price
// book (owner, 2026-12-25). Scan a code on top: an item the store has
// opens; a code the shared products know fills the name; any other
// code is typed in. The boxes are Gilbarco's Item Maintenance plus
// what the store pays (api/Modules/Catalog/CLAUDE.md); nothing else is
// asked.

const LIST = "/price-book";
const TABS = ["item", "purchases", "history"] as const;
type Tab = (typeof TABS)[number];
const TAB_WORDS = {
  item: "item.title", purchases: "bought.tab", history: "item.history",
} as const satisfies Record<Tab, MessageKey>;

export default function ItemPage() {
  useT(); // re-render on a language switch
  const { id } = useParams();
  const { key, state } = useLocation();
  const itemId = id == null ? null : Number(id);
  const item = useItem(itemId);
  const arrived = (state ?? {}) as ItemArrival;

  if (itemId == null) {
    return <ItemForm key={key} existing={null} arrived={arrived} />;
  }
  if (!item.data) {
    if (!item.isError) return <PageSkeleton />;
    return (
      <PageShell>
        <PageCrumbs current={t("item.title")} />
        <ErrorState
          message={apiErrorMessage(item.error, t("item.loadFailed"))}
          onRetry={() => { void item.refetch(); }}
        />
      </PageShell>
    );
  }
  // A later refresh that failed takes no half-typed item away.
  return <ItemForm key={itemId} existing={item.data.item} arrived={arrived} />;
}

interface Notice { tone: AlertTone; text: string }

/** What a lookup says about a code the store does not sell yet. */
function noticeOf(found: ScanLookup): Notice {
  if (found.kind === "invalid") return { tone: "error", text: t("item.scanBad") };
  return found.product
    ? { tone: "success", text: t("item.scanKnown") }
    : { tone: "warning", text: t("item.scanUnknown") };
}

function startOf(
  existing: PriceBookItem | null, { scan, start }: ItemArrival,
): ItemDraft {
  if (existing) return draftOf(existing);
  return {
    ...EMPTY_ITEM, ...start,
    code: scan?.code ?? "",
    name: scan?.product?.name ?? "",
    size: scan?.product?.size ?? "",
  };
}

function ItemForm({ existing, arrived }: {
  existing: PriceBookItem | null;
  arrived: ItemArrival;
}) {
  const navigate = useNavigate();
  const toast = useToast();
  const qc = useQueryClient();
  const [search, setSearch] = useSearchParams();
  // Back to the category or price group it was opened from.
  const { back = LIST, start } = arrived;
  const keep = { back: arrived.back, start } satisfies ItemArrival;
  // What the store pays its vendors is behind the Purchases box.
  const tabs = TABS.filter(
    (name) => name !== "purchases" || hasPermission("purchases", "read"),
  );
  const tab: Tab = existing == null ? "item"
    : tabs.find((name) => name === search.get("tab")) ?? "item";

  const departments = useDepartments();
  const categories = useCategories();
  const groups = usePriceGroups();
  const vendors = useVendors();

  const [opened] = useState(() => startOf(existing, arrived));
  const [d, setDraft] = useState(opened);
  const set = (change: Partial<ItemDraft>) => setDraft((cur) => withChange(cur, change));
  // A code alone is no work to lose: the next scan replaces it.
  const { dirty, markSaved } = useDirtyBaseline(
    { ...d, costFrom: null, packCost: 0, ...(existing ? {} : { code: "" }) },
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [groupAsk, setGroupAsk] = useState<
    { group: string; count: number; again: boolean } | null>(null);
  const [adding, setAdding] = useState<AddingList | null>(null);
  const guard = useUnsavedGuard(dirty && !busy, { message: t("item.unsaved") });

  // The scan box. On a new item it holds the item's own code.
  const [typed, setTyped] = useState("");
  const [finding, setFinding] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(() =>
    arrived.found ? { tone: "info", text: t("item.scanHere") }
      : arrived.scan ? noticeOf(arrived.scan) : null);
  // What the last lookup filled in, so another code takes it out again
  // and never what a person typed.
  const filled = useRef({
    name: arrived.scan?.product?.name ?? "",
    size: arrived.scan?.product?.size ?? "",
  });
  const code = existing ? typed : d.code;
  const scanBox = useRef<HTMLDivElement>(null);
  const form = useRef<HTMLFormElement>(null);

  // "Repeat last values" copies the item saved just before this one.
  const [last, setLast] = useState<ItemDraft | null>(null);
  const [repeat, setRepeat] = useState(false);

  function focusScan() {
    scanBox.current?.querySelector("input")?.focus();
  }
  useEffect(() => { if (!existing) focusScan(); }, [existing]);

  function codeTyped(next: string) {
    setNotice(null);
    if (existing) { setTyped(next); return; }
    const was = filled.current;
    filled.current = { name: "", size: "" };
    setDraft((cur) => ({
      ...cur,
      code: next,
      name: was.name && cur.name === was.name ? "" : cur.name,
      size: was.size && cur.size === was.size ? "" : cur.size,
    }));
  }

  async function find() {
    const wanted = code.trim();
    if (!wanted || finding) return;
    setFinding(true);
    try {
      const found = await lookupScanCode(wanted);
      const theirs = found.item;
      if (theirs) {
        if (theirs.id === existing?.id) {
          setNotice({ tone: "info", text: t("item.scanHere") });
          return;
        }
        guard.confirmLeave(() => navigate(
          `${LIST}/${theirs.id}`, { state: { ...keep, found: true } satisfies ItemArrival },
        ));
      } else if (existing) {
        if (found.kind === "invalid") setNotice(noticeOf(found));
        else {
          guard.confirmLeave(() => navigate(
            `${LIST}/new`, { state: { ...keep, scan: found } satisfies ItemArrival },
          ));
        }
      } else {
        const product = found.product;
        const name = !d.name.trim() && product ? product.name : "";
        const size = !d.size.trim() && product ? product.size : "";
        filled.current = { name, size };
        set({
          code: found.code || wanted,
          ...(name ? { name } : {}), ...(size ? { size } : {}),
        });
        setNotice(noticeOf(found));
        // On to the first box that is still the person's to fill.
        const next = form.current?.elements.namedItem(
          product || d.name.trim() ? "item-department" : "item-name",
        );
        if (next instanceof HTMLElement) next.focus();
      }
    } catch (err) {
      setNotice({ tone: "error", text: apiErrorMessage(err, t("item.findFailed")) });
    } finally {
      setFinding(false);
    }
  }

  async function save(again: boolean, wholeGroup = false) {
    setBusy(true);
    setError(null);
    try {
      const { item } = existing
        ? await updateItem(existing.id, changesOf(d, opened, wholeGroup))
        : await createItem(bodyOf(d, wholeGroup));
      setGroupAsk(null);
      toast({
        message: t(existing ? "pb.itemSaved" : "pb.itemAdded", { name: item.name }),
        tone: "success",
      });
      void qc.invalidateQueries({ queryKey: ["catalog"] });
      if (!again) {
        guard.proceed(() => navigate(back));
        return;
      }
      setLast(d);
      setDraft(repeat ? repeatOf(d) : { ...EMPTY_ITEM, ...start });
      filled.current = { name: "", size: "" };
      setNotice(null);
      markSaved();
      focusScan();
    } catch (err) {
      const question = groupPriceQuestion(err);
      if (question && !wholeGroup) setGroupAsk({ ...question, again });
      else {
        setGroupAsk(null);
        setError(apiErrorMessage(err, t("pb.saveFailed")));
        showFirstError(form.current ?? undefined);
      }
    }
    setBusy(false);
  }

  function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!d.code.trim()) {
      setNotice({ tone: "error", text: t("item.codeNeeded") });
      focusScan();
      return;
    }
    const holds = form.current?.elements.namedItem("item-pack-units");
    if (d.packId != null && Number(d.packUnits) < 2) {
      setError(t("srv.packUnits"));
      if (holds instanceof HTMLInputElement) {
        holds.closest("details")?.setAttribute("open", "");
        holds.focus();
      }
      return;
    }
    const pressed = (e.nativeEvent as SubmitEvent).submitter;
    void save(pressed?.getAttribute("name") === "again");
  }

  const department = departments.data?.departments
    .find((row) => String(row.id) === d.departmentId);
  const groupRows = groups.data?.price_groups ?? [];
  const title = existing?.name ?? t("pb.addItemTitle");

  return (
    <PageShell>
      <PageCrumbs current={existing ? existing.name : t("pb.addItemTitle")} />
      <PageHeader
        title={title}
        subtitle={existing && <span className="ds-mono">{existing.pos_code}</span>}
      />
      <Card className={styles.scan}>
        <ScanBox
          ref={scanBox} label={t("posTx.colScanCode")} required={!existing}
          value={code} onChange={codeTyped} onEnter={() => { void find(); }}
          button={t("item.find")} busy={finding}
          placeholder={t(existing ? "item.scanOther" : "item.scanPlaceholder")}
        >
          {!existing && (
            <Checkbox
              checked={repeat}
              onChange={(next) => {
                setRepeat(next);
                if (next && last && !dirty) {
                  setDraft({ ...repeatOf(last), code: d.code });
                  markSaved();
                }
              }}
            >
              {t("item.repeat")}
              <span className={styles.note}>{t("item.repeatNote")}</span>
            </Checkbox>
          )}
        </ScanBox>
        {notice && <Alert tone={notice.tone}>{notice.text}</Alert>}
      </Card>
      {existing && (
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
      )}
      {existing && tab === "purchases" && <ItemPurchases itemId={existing.id} />}
      {existing && tab === "history" && <PriceHistory itemId={existing.id} />}
      <form
        ref={form} onSubmit={onSubmit} className="ds-form ds-form--roomy"
        hidden={tab !== "item"} aria-label={title}
      >
        <div className={styles.columns}>
          <div className={styles.cards}>
            <ItemDetailsCard
              d={d} set={set} isNew={!existing}
              departments={departments.data?.departments}
              categories={categories.data?.categories ?? []}
              groups={groupRows}
              vendors={vendors.data?.vendors ?? []}
              onAdd={setAdding}
            />
            <PriceDetailsCard
              key={existing?.id ?? "new"}
              d={d} set={set}
              savedPrice={existing && String(existing.price_group_id) === d.priceGroupId
                ? existing.price : null}
              group={groupRows.find((g) => String(g.id) === d.priceGroupId)}
            />
            <PosDetailsCard d={d} set={set} department={department} />
          </div>
          <aside className={styles.side} aria-label={t("item.summary")}>
            <ItemSummary d={d} />
            {existing && <ItemStockCard itemId={existing.id} />}
          </aside>
        </div>
        {error && (
          <div data-save-error tabIndex={-1}>
            <Alert tone="error">{error}</Alert>
          </div>
        )}
        <FormActions guard={guard} sticky>
          <Button
            tone="secondary"
            onClick={() => guard.confirmLeave(() => navigate(back))}
          >
            {t("common.cancel")}
          </Button>
          {!existing && (
            <Button type="submit" name="again" tone="secondary" disabled={busy}>
              {t("item.saveAnother")}
            </Button>
          )}
          <Button type="submit" busy={busy}>
            {existing ? t("common.saveChanges") : t("item.save")}
          </Button>
        </FormActions>
      </form>
      <ConfirmDialog
        open={groupAsk != null}
        title={t("item.groupTitle", { name: groupAsk?.group ?? "" })}
        message={tn("item.groupBody", groupAsk?.count ?? 0, fmtNumber, {
          price: fmtMoney2(d.price),
        })}
        confirmLabel={t("item.groupYes")}
        busy={busy}
        onConfirm={() => { void save(groupAsk?.again ?? false, true); }}
        onCancel={() => setGroupAsk(null)}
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
      key: "price", header: t("posTx.colPrice"), align: "right",
      render: (c) => fmtMoney2(c.price),
    },
    {
      key: "margin", header: t("item.marginShort"), align: "right",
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
