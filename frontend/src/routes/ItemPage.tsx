import {
  useCallback, useEffect, useRef, useState, type FormEvent,
} from "react";
import { flushSync } from "react-dom";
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
import type { FindNotice, NewItemStart } from "../lib/findItem";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import {
  bodyOf, changesOf, draftOf, EMPTY_ITEM, firstCount, repeatOf, withChange,
  type ItemArrival, type ItemDraft,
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
import { ScanBox, ScanNotice } from "../components/ScanBox";
import {
  Alert, Button, Card, Checkbox, ConfirmDialog, DataTable, ErrorState,
  FormActions, PageHeader, PageShell, PageSkeleton, TabsBar,
  TabsButton, useToast, type DataColumn,
} from "../components/ui";
import styles from "./ItemPage.module.css";
import { t, tn, useT, type MessageKey } from "../i18n";

// /app/price-book/new and /price-book/:id — one item of the price
// book (owner, 2026-12-25). The box on top only finds (owner,
// 2026-12-28): an item the store has opens with everything filled in, a
// UPC it does not have goes into the item's own UPC box below, with the
// name when the shared products know it. The boxes are Gilbarco's Item Maintenance plus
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

/** What a lookup says about a UPC the store does not sell yet. */
function noticeOf(found: ScanLookup): FindNotice {
  if (found.kind === "invalid") return { tone: "error", text: t("item.scanBad") };
  return found.product
    ? { tone: "success", text: t("item.scanKnown") }
    : { tone: "warning", text: t("item.scanUnknown") };
}

function startOf(
  existing: PriceBookItem | null, { scan, name, start }: ItemArrival,
): ItemDraft {
  if (existing) return draftOf(existing);
  return {
    ...EMPTY_ITEM, ...start,
    code: scan?.code ?? "",
    name: name ?? scan?.product?.name ?? "",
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
  // As it is when a lookup comes back, not when it left.
  const latest = useRef(d);
  useEffect(() => { latest.current = d; }, [d]);
  // A UPC alone, and what a lookup filled in with it, is no work to
  // lose: the next scan replaces it (`fill`).
  const { dirty, markSaved } = useDirtyBaseline(
    { ...d, costFrom: null, packCost: 0, ...(existing ? {} : { code: "" }) },
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [groupAsk, setGroupAsk] = useState<
    { group: string; count: number; again: boolean } | null>(null);
  const [adding, setAdding] = useState<AddingList | null>(null);
  const guard = useUnsavedGuard(dirty && !busy, { message: t("item.unsaved") });
  const typedSome = useRef(dirty);
  useEffect(() => { typedSome.current = dirty; }, [dirty]);
  const fill = (change: Partial<ItemDraft>) => {
    set(change);
    if (!typedSome.current) markSaved();
  };

  // The box on top, and what the last find said.
  const [typed, setTyped] = useState("");
  const [finding, setFinding] = useState(false);
  const [notice, setNotice] = useState<FindNotice | null>(() =>
    arrived.found ? { tone: "info", text: t("item.scanHere") }
      : arrived.scan ? noticeOf(arrived.scan) : null);
  // What the last lookup filled in, so another UPC takes it out again
  // and never what a person typed.
  const filled = useRef({
    name: arrived.scan?.product?.name ?? "",
    size: arrived.scan?.product?.size ?? "",
  });
  // The UPC box: what was looked up last, and what was wrong with it.
  const checked = useRef(d.code);
  // (`unasked`: nobody could say, so Save asks the server itself).
  const [wrong, setWrong] = useState<
    { code: string; text: string; item?: PriceBookItem; unasked?: boolean } | null>(null);
  const scanBox = useRef<HTMLDivElement>(null);
  const form = useRef<HTMLFormElement>(null);

  // "Repeat last values" copies the item saved just before this one.
  const [last, setLast] = useState<ItemDraft | null>(null);
  const [repeat, setRepeat] = useState(false);

  function focusScan() {
    scanBox.current?.querySelector("input")?.focus();
  }
  const focusBox = useCallback((name: string) => {
    const next = form.current?.elements.namedItem(name);
    if (next instanceof HTMLElement) next.focus();
  }, []);
  /** On to the first box that is still the person's to fill. */
  const focusNext = () => focusBox(
    latest.current.name.trim() || filled.current.name ? "item-department" : "item-name",
  );
  useEffect(() => {
    if (existing) return;
    // Its name is there, typed on the page before: its UPC is next.
    if (arrived.name) focusBox("item-code");
    else focusScan();
  }, [existing, arrived.name, focusBox]);

  const openItem = (item: PriceBookItem) => guard.confirmLeave(() => navigate(
    `${LIST}/${item.id}`, { state: { ...keep, found: true } satisfies ItemArrival },
  ));

  /** The item of the list, or the one that has the UPC. */
  function pick(item: PriceBookItem) {
    setTyped("");
    if (item.id === existing?.id) {
      setNotice({ tone: "info", text: t("item.scanHere") });
    } else openItem(item);
  }

  /** What came of a UPC goes into the form: the UPC, and the name and the
   *  size when the shared products know them and nobody typed one. */
  function take(found: ScanLookup, wanted: string) {
    const own = (now: string, was: string) => (was && now === was ? "" : now);
    const name = own(latest.current.name, filled.current.name);
    const size = own(latest.current.size, filled.current.size);
    filled.current = {
      name: name.trim() ? "" : found.product?.name ?? "",
      size: size.trim() ? "" : found.product?.size ?? "",
    };
    const code = found.code || wanted;
    checked.current = code;
    setWrong(null);
    flushSync(() => fill({
      code, name: name.trim() ? name : filled.current.name,
      size: size.trim() ? size : filled.current.size,
    }));
    // Somebody is there already: what they type now is the name, not
    // something behind the one that just came.
    const at = document.activeElement;
    if (filled.current.name && at instanceof HTMLInputElement
      && at.name === "item-name") at.select();
  }

  /** The page is about one already: the item it was opened for, or a new
   *  one somebody has typed. Another new one starts on a page of its own. */
  function isAnother({ name, scan }: NewItemStart) {
    if (existing) return true;
    const cur = latest.current;
    const named = cur.name.trim() !== "" && cur.name !== filled.current.name;
    return named && (name != null
      || (cur.code.trim() !== "" && cur.code.trim() !== scan?.code));
  }

  /** "Add as a new item", from the list or the line under the box. */
  function addNew(start: NewItemStart) {
    setTyped("");
    if (isAnother(start)) {
      guard.confirmLeave(() => navigate(
        `${LIST}/new`, { state: { ...keep, ...start } satisfies ItemArrival },
      ));
    } else if (start.scan) {
      take(start.scan, "");
      setNotice(noticeOf(start.scan));
      focusNext();
    } else {
      // A name the shared products gave belongs to the UPC beside it: with
      // another name, that UPC and its size are another product's.
      const was = filled.current;
      const others = was.name !== "";
      if (others) {
        filled.current = { name: "", size: "" };
        checked.current = "";
        setWrong(null);
      }
      set({
        name: start.name, ...(others && {
          code: "", size: latest.current.size === was.size ? "" : latest.current.size,
        }),
      });
      setNotice(null);
      focusBox("item-code");
    }
  }

  async function find(wanted: string, byHand: boolean) {
    setFinding(true);
    setNotice(null);
    try {
      const found = await lookupScanCode(wanted, byHand);
      if (found.item) pick(found.item);
      else if (found.kind === "invalid") {
        setTyped(wanted);
        setNotice(noticeOf(found));
      } else if (isAnother({ scan: found })) {
        setTyped("");
        setNotice({
          tone: "warning", start: { scan: found },
          text: t("itemList.notInBook", { code: wanted }),
        });
      } else addNew({ scan: found });
    } catch (err) {
      setTyped(wanted);
      setNotice({ tone: "error", text: apiErrorMessage(err, t("item.findFailed")) });
    } finally {
      setFinding(false);
    }
  }

  // ── The UPC box ──
  function codeTyped(code: string) {
    setNotice(null);
    if (existing) return set({ code });
    const was = filled.current;
    const { name, size } = latest.current;
    filled.current = { name: "", size: "" };
    fill({
      code,
      name: was.name && name === was.name ? "" : name,
      size: was.size && size === was.size ? "" : size,
    });
  }

  /** Left, or Enter in it: whose UPC is this? `onward`: to the next box
   *  when it is nobody's. */
  async function checkCode(onward: boolean) {
    const wanted = latest.current.code.trim();
    if (!wanted || wanted === existing?.pos_code) return setWrong(null);
    if (wanted === checked.current) {
      if (onward && !existing && wrong?.code !== wanted) focusNext();
      return;
    }
    checked.current = wanted;
    try {
      const found = await lookupScanCode(wanted);
      if (latest.current.code.trim() !== wanted) return;
      if (found.kind === "invalid") setWrong({ code: wanted, text: t("item.scanBad") });
      else if (found.item && found.item.id !== existing?.id) {
        setWrong({
          code: wanted, item: found.item,
          text: t("item.codeTaken", { name: found.item.name }),
        });
      } else if (existing) setWrong(null);
      else {
        take(found, wanted);
        setNotice(noticeOf(found));
        if (onward) focusNext();
      }
    } catch (err) {
      checked.current = ""; // the next Enter asks again
      if (latest.current.code.trim() !== wanted) return;
      setWrong({
        code: wanted, unasked: true, text: apiErrorMessage(err, t("item.findFailed")),
      });
    }
  }
  const wrongNow = wrong?.code === d.code.trim() ? wrong : null;

  async function save(again: boolean, wholeGroup = false) {
    setBusy(true);
    setError(null);
    try {
      const { item } = existing
        ? await updateItem(existing.id, changesOf(d, opened, wholeGroup))
        : await createItem({ ...bodyOf(d, wholeGroup), in_stock: firstCount(d) });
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
      checked.current = "";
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
    if (wrongNow && !wrongNow.unasked) {
      // Asked again: the item that had it may be gone since.
      checked.current = "";
      void checkCode(false);
      return focusBox("item-code");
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
        subtitle={existing && (
          <>{t("item.upc")} <span className="ds-mono">{existing.pos_code}</span></>
        )}
      />
      <Card className={styles.scan}>
        <ScanBox
          ref={scanBox} value={typed} onChange={setTyped} busy={finding}
          onPick={pick} onCode={(code, byHand) => { void find(code, byHand); }} onNew={addNew}
          onScanStart={() => { const was = latest.current; return () => setDraft(was); }}
          button={t("item.find")}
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
        {notice && <ScanNotice notice={notice} onNew={addNew} />}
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
              d={d} set={set}
              onCode={codeTyped} onCodeDone={(onward) => { void checkCode(onward); }}
              codeError={wrongNow && (
                <>
                  {wrongNow.text}{" "}
                  {wrongNow.item && (
                    <Button
                      size="sm" tone="ghost"
                      onClick={() => openItem(wrongNow.item!)}
                    >
                      {t("itemList.open", { name: wrongNow.item.name })}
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
            {t(existing ? "common.saveChanges" : "pb.addItemTitle")}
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
