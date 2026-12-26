import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  countItem, forgetCounts, useItemStock, type ItemStock,
} from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import { formatDate, formatTimestamp } from "../lib/datetime";
import { fmtQuantity } from "../lib/formatters";
import { countTotal, type Counts } from "../lib/stockCount";
import { CountBoxes } from "./CountBoxes";
import { TimezoneFirst } from "./TimezoneFirst";
import {
  Alert, AppLink, Button, Card, ConfirmDialog, ErrorState, InfoList, InfoRow, Modal,
  ModalActions, Section, useToast,
} from "./ui";
import styles from "./ItemStockCard.module.css";
import { t, tn, useT } from "../i18n";

/** "+24", "−3", and a plain 0. */
const signed = (sign: string, units: number) =>
  `${units ? sign : ""}${fmtQuantity(units)}`;

/** How many of an item are left, on its own page. A carton shows the
 *  single it holds: the two share one stock. */
export function ItemStockCard({ itemId }: { itemId: number }) {
  useT(); // re-render on a language switch
  const qc = useQueryClient();
  const toast = useToast();
  const shelf = useItemStock(itemId);
  const [counting, setCounting] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [busy, setBusy] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: ["catalog"] });

  if (!shelf.data) {
    return (
      <Card>
        <Section title={t("pb.tabStock")}>
          {shelf.isError && (
            <ErrorState
              message={apiErrorMessage(shelf.error, t("stock.loadFailed"))}
              onRetry={() => { void shelf.refetch(); }}
            />
          )}
        </Section>
      </Card>
    );
  }
  const {
    item, stock, sales_through: through, needs_timezone: noTimezone,
  } = shelf.data;

  async function stop() {
    setBusy(true);
    try {
      await forgetCounts(itemId);
      setStopping(false);
      toast({ message: t("stock.stopped", { name: item.name }), tone: "success" });
      await refresh();
    } catch (err) {
      setStopping(false);
      toast({ message: apiErrorMessage(err, t("pb.saveFailed")), tone: "error" });
    }
    setBusy(false);
  }

  return (
    <Card>
      <Section title={t("pb.tabStock")} tip={t("stock.tip")}>
        {item.item_id !== itemId && (
          <p className={styles.text}>
            {t("stock.sharedWith")}{" "}
            <AppLink to={`/price-book/${item.item_id}`}>{item.name}</AppLink>
          </p>
        )}
        {stock ? (
          <>
            <InfoList>
              <InfoRow
                label={t("stock.onHand")} emphasis
                value={stock.on_hand < 0
                  ? <span className={styles.below}>{fmtQuantity(stock.on_hand)}</span>
                  : fmtQuantity(stock.on_hand)}
              />
              <InfoRow
                label={t("stock.countedOn", { date: formatTimestamp(stock.counted_at) })}
                money value={fmtQuantity(stock.counted)}
              />
              <InfoRow
                label={t("stock.received")} money value={signed("+", stock.received)}
              />
              <InfoRow
                label={t("stock.sold")} money value={signed("−", stock.sold)}
              />
            </InfoList>
            {stock.on_hand < 0 && (
              <Alert tone="warning">{t("stock.belowZero")}</Alert>
            )}
            <p className={styles.text}>
              {through ? t("stock.through", { date: formatDate(through) })
                : t("stock.noSales")}
            </p>
          </>
        ) : <p className={styles.text}>{t("stock.notCounted")}</p>}
        {item.packs.map((pack) => (
          <p key={pack.item_id} className={styles.text}>
            <AppLink to={`/price-book/${pack.item_id}`}>{pack.name}</AppLink>
            {" "}{tn("stock.packHolds", pack.units, fmtQuantity)}
          </p>
        ))}
        {noTimezone && <TimezoneFirst />}
        <div className={styles.buttons}>
          {!noTimezone && (
            <Button tone="secondary" onClick={() => setCounting(true)}>
              {t("stock.countNow")}
            </Button>
          )}
          {stock && (
            <Button tone="secondary" onClick={() => setStopping(true)}>
              {t("stock.stop")}
            </Button>
          )}
        </div>
      </Section>
      {counting && (
        <CountNow
          item={item} onClose={() => setCounting(false)}
          onDone={(count) => {
            setCounting(false);
            toast({
              message: t("stock.countSaved", {
                name: item.name, count: fmtQuantity(count),
              }),
              tone: "success",
            });
            void refresh();
          }}
        />
      )}
      <ConfirmDialog
        open={stopping} busy={busy} title={t("stock.stopTitle")}
        message={t("stock.stopBody", { name: item.name })}
        confirmLabel={t("stock.stop")}
        onConfirm={() => { void stop(); }} onCancel={() => setStopping(false)}
      />
    </Card>
  );
}

function CountNow({ item, onClose, onDone }: {
  item: ItemStock["item"];
  onClose: () => void;
  onDone: (count: number) => void;
}) {
  const [counts, setCounts] = useState<Counts>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const total = countTotal(item, counts);

  async function save() {
    if (busy) return;
    if (total == null) {
      setError(t("count.typeFirst"));
      return;
    }
    setBusy(true);
    try {
      await countItem(item.item_id, total);
      onDone(total);
    } catch (err) {
      setError(apiErrorMessage(err, t("pb.saveFailed")));
      setBusy(false);
    }
  }

  return (
    <Modal
      open title={t("count.title")} onClose={onClose} disabled={busy}
      actions={(
        <ModalActions>
          <Button tone="secondary" disabled={busy} onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button busy={busy} onClick={() => { void save(); }}>
            {t("count.save")}
          </Button>
        </ModalActions>
      )}
    >
      {error && <Alert tone="error">{error}</Alert>}
      <p className={styles.text}>{t("count.everything", { name: item.name })}</p>
      <CountBoxes
        item={item} counts={counts} onChange={setCounts}
        onEnter={() => { void save(); }}
      />
    </Modal>
  );
}
