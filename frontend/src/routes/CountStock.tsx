import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  countItem, fetchItemStock, lookupScanCode, type CountedItem,
  type ScanLookup,
} from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import { fmtQuantity } from "../lib/formatters";
import type { ItemArrival } from "../lib/itemForm";
import {
  countTotal, ONE, packKey, type Counts,
} from "../lib/stockCount";
import { useInTurn } from "../lib/useInTurn";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import { CountBoxes } from "../components/CountBoxes";
import { PageCrumbs } from "../components/PageCrumbs";
import { ScanBox } from "../components/ScanBox";
import { TimezoneFirst } from "../components/TimezoneFirst";
import {
  Alert, Button, Card, DataTable, PageHeader, PageShell, Section,
  SectionTitle, type AlertTone, type DataColumn,
} from "../components/ui";
import styles from "./CountStock.module.css";
import { t, useT } from "../i18n";

// /app/price-book/count: walk the shelf with a scanner. Scan an item,
// type how many there are, press Enter; the next scan. Every count is
// saved by itself, so the work can stop at any shelf. Nobody has to
// count a whole store: an item is followed from its first count on.

const HERE = "/price-book/count";
const STOCK = "/price-book?tab=stock";

interface Entry {
  item: CountedItem;
  counts: Counts;
  /** What it was before this count; null = never counted. */
  before: number | null;
  /** As saved here; null while it is not. */
  saved: number | null;
}

interface Notice { tone: AlertTone; text: string; scan?: ScanLookup }

export default function CountStock() {
  useT(); // re-render on a language switch
  const navigate = useNavigate();
  const qc = useQueryClient();
  const inTurn = useInTurn();
  const [code, setCode] = useState("");
  const [notice, setNotice] = useState<Notice | null>(null);
  // Newest first; the first one is being counted while `open`.
  const [entries, setEntries] = useState<Entry[]>([]);
  const [open, setOpen] = useState(false);
  // The box to go to next; a new object goes there again.
  const [box, setBox] = useState<{ key: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [noTimezone, setNoTimezone] = useState(false);
  const scanRow = useRef<HTMLDivElement>(null);
  const boxes = useRef<HTMLDivElement>(null);
  const current = open ? entries[0] : undefined;
  const total = current && countTotal(current.item, current.counts);
  const typed = current != null
    && Object.values(current.counts).some((text) => text !== "")
    && total !== current.saved;
  useUnsavedGuard(typed && !busy, { message: t("count.unsaved") });

  // What the scan queue reads: the page as it is, not as it was.
  const now = useRef(entries);
  function put(next: Entry[]) {
    now.current = next;
    setEntries(next);
  }

  function focusScan() {
    scanRow.current?.querySelector("input")?.focus();
  }
  useEffect(focusScan, []);
  // The scanned thing's own box: a carton's, or how many loose ones.
  useEffect(() => {
    if (box == null) return;
    const input = boxes.current?.querySelector<HTMLInputElement>(`[name="${box.key}"]`);
    input?.focus();
    input?.select();
  }, [box]);

  function scanned() {
    const wanted = code.trim();
    if (!wanted) return;
    setCode("");
    void inTurn(async () => {
      // A number typed and not saved yet is saved first.
      if (typed && !await save()) return;
      await find(wanted);
    });
  }

  async function find(wanted: string) {
    setBusy(true);
    try {
      const found = await lookupScanCode(wanted);
      if (!found.item) {
        setNotice(found.kind === "invalid"
          ? { tone: "error", text: `${wanted}: ${t("item.scanBad")}` }
          : {
            tone: "warning", scan: found,
            text: t("itemList.notInBook", { code: wanted }),
          });
        return;
      }
      const { item, stock, needs_timezone } = await fetchItemStock(found.item.id);
      setNoTimezone(needs_timezone);
      if (needs_timezone) {
        setNotice(null);
        return;
      }
      const was = now.current.find((e) => e.item.item_id === item.item_id);
      put([
        was ? { ...was, item } : {
          item, counts: {}, before: stock?.on_hand ?? null, saved: null,
        },
        ...now.current.filter((e) => e !== was),
      ]);
      setNotice(null);
      setOpen(true);
      setBox({
        key: found.item.pack_of_item_id != null ? packKey(found.item.id) : ONE,
      });
    } catch (err) {
      setNotice({
        tone: "error",
        text: `${wanted}: ${apiErrorMessage(err, t("item.findFailed"))}`,
      });
    } finally {
      setBusy(false);
    }
  }

  async function save(): Promise<boolean> {
    if (!current || total == null) {
      setNotice({ tone: "error", text: t("count.typeFirst") });
      return false;
    }
    setBusy(true);
    try {
      await countItem(current.item.item_id, total);
      put(now.current.map((e) => (
        e.item.item_id === current.item.item_id ? { ...e, saved: total } : e
      )));
      setOpen(false);
      setNotice({
        tone: "success",
        text: t("count.saved", {
          name: current.item.name, count: fmtQuantity(total),
        }),
      });
      void qc.invalidateQueries({ queryKey: ["catalog"] });
      focusScan();
      return true;
    } catch (err) {
      setNotice({
        tone: "error",
        text: `${current.item.name}: ${apiErrorMessage(err, t("pb.saveFailed"))}`,
      });
      return false;
    } finally {
      setBusy(false);
    }
  }

  const done = entries.filter((e) => e.saved != null);
  const columns: DataColumn<Entry>[] = [
    { key: "name", header: t("posTx.colItem"), render: (e) => e.item.name },
    {
      key: "counted", header: t("count.colCounted"), align: "right",
      render: (e) => fmtQuantity(e.saved),
    },
    {
      key: "before", header: t("count.colBefore"), align: "right",
      render: (e) => (e.before == null ? "—" : fmtQuantity(e.before)),
    },
    {
      key: "difference", header: t("count.colDifference"), align: "right",
      render: (e) => <Difference entry={e} />,
    },
  ];

  return (
    <PageShell maxWidth="60rem">
      <PageCrumbs
        via={[{ label: t("pb.tabStock"), to: STOCK }]} current={t("count.title")}
      />
      <PageHeader
        title={t("count.title")} subtitle={t("count.subtitle")}
        actions={(
          <Button tone="secondary" onClick={() => navigate(STOCK)}>
            {t("count.done")}
          </Button>
        )}
      />
      <Card className={styles.scan}>
        <ScanBox
          ref={scanRow} label={t("invForm.scanLabel")} value={code}
          onChange={setCode} onEnter={scanned} button={t("item.find")}
          placeholder={t("item.scanPlaceholder")}
        />
        {noTimezone && <TimezoneFirst />}
        {notice && (
          <Alert tone={notice.tone}>
            {notice.text}
            {notice.scan && (
              <div className="ds-alert-actions">
                <Button
                  size="sm" tone="secondary"
                  onClick={() => navigate("/price-book/new", {
                    state: { back: HERE, scan: notice.scan } satisfies ItemArrival,
                  })}
                >
                  {t("itemList.addNew")}
                </Button>
              </div>
            )}
          </Alert>
        )}
        {current && (
          <div ref={boxes} className={styles.current}>
            <SectionTitle>{current.item.name}</SectionTitle>
            <p className={styles.was}>
              <span className="ds-mono">{current.item.pos_code}</span>
              {" · "}
              {current.before == null ? t("count.never")
                : t("count.should", { count: fmtQuantity(current.before) })}
            </p>
            <CountBoxes
              item={current.item} counts={current.counts}
              onChange={(counts) => put(now.current.map((e, i) => (
                i === 0 ? { ...e, counts } : e
              )))}
              onEnter={() => { void inTurn(save); }}
            />
            <div className={styles.save}>
              <Button
                size="lg" busy={busy} onClick={() => { void inTurn(save); }}
              >
                {t("count.save")}
              </Button>
            </div>
          </div>
        )}
      </Card>
      {done.length > 0 && (
        <Card>
          <Section title={t("count.justNow")}>
            <DataTable
              columns={columns} rows={done} rowKey={(e) => e.item.item_id}
              emptyTitle={t("count.never")}
              rowLabel={(e) => t("count.again", { name: e.item.name })}
              onRowClick={(e) => {
                put([e, ...now.current.filter((x) => x !== e)]);
                setNotice(null);
                setOpen(true);
                setBox({ key: ONE });
              }}
            />
          </Section>
        </Card>
      )}
    </PageShell>
  );
}

/** What is missing or over against what should have been there. */
function Difference({ entry: { before, saved } }: { entry: Entry }) {
  if (before == null || saved == null) return "—";
  const off = Math.round((saved - before) * 1000) / 1000;
  if (off === 0) return "0";
  return (
    <span className={off < 0 ? styles.short : styles.over}>
      {off > 0 ? "+" : "−"}{fmtQuantity(Math.abs(off))}
    </span>
  );
}
