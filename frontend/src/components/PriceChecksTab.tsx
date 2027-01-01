import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { BELL_QUERY_KEY } from "../api/bell";
import {
  decidePrice, usePriceChecks, type AtRegister, type CostUp,
} from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import type { ItemArrival } from "../lib/itemForm";
import { marginOf, priceAfterCost } from "../lib/itemPrice";
import { DEFAULT_PAGE_SIZE, pageOf } from "../lib/pagination";
import { useLocalFilters } from "../lib/useLocalFilters";
import {
  AppLink, Button, Card, DataTable, ErrorState, MoneyInput, PageSkeleton,
  Section, useToast, type DataColumn, searchRows, SHORT_LIST,
} from "./ui";
import styles from "./PriceChecksTab.module.css";
import { t, tn, useT } from "../i18n";

// Price book → Prices to check: the items whose cost went up, each with
// a new price to take or change, and the prices that still have to be
// changed at the register. Nothing changes until a person says so.

/** An item opened from here comes back here. */
const BACK = { back: "/price-book?tab=checks" } satisfies ItemArrival;

const pct = (n: number | null) => (n == null ? "—" : `${n.toFixed(2)}%`);

export function PriceChecksTab() {
  useT(); // re-render on a language switch
  const checks = usePriceChecks();
  const qc = useQueryClient();
  const toast = useToast();
  // The prices typed over the suggested ones.
  const [typed, setTyped] = useState<Readonly<Record<number, number>>>({});
  const [busy, setBusy] = useState<number | null>(null);
  const [page, setPage] = useState(1);
  const filters = useLocalFilters({ q: "" });

  if (checks.isLoading) return <PageSkeleton />;
  if (!checks.data) {
    return (
      <ErrorState
        message={apiErrorMessage(checks.error, t("checks.loadFailed"))}
        onRetry={() => { void checks.refetch(); }}
      />
    );
  }

  async function decide(id: number, name: string, price: number | null, now: number) {
    setBusy(id);
    try {
      await decidePrice(id, price);
      toast({
        message: t(price == null ? "checks.kept" : "checks.changed", {
          name, price: fmtMoney2(price ?? now),
        }),
        tone: "success",
      });
      void qc.invalidateQueries({ queryKey: BELL_QUERY_KEY });
      await qc.invalidateQueries({ queryKey: ["catalog"] });
    } catch (err) {
      toast({ message: apiErrorMessage(err, t("pb.saveFailed")), tone: "error" });
    }
    setBusy(null);
  }

  const { costs_up: costsUp, at_register: atRegister } = checks.data;
  const nameOf = (row: CostUp) => row.price_group_name || row.name;
  const priceOf = (row: CostUp) =>
    typed[row.item_id] ?? priceAfterCost(row) ?? row.price;

  const up: DataColumn<CostUp>[] = [
    {
      key: "name", header: t("posTx.colItem"),
      render: (row) => (
        <>
          <AppLink to={`/price-book/${row.item_id}`} state={BACK}>{nameOf(row)}</AppLink>
          {row.items > 1 && (
            <span className={styles.note}>
              {tn("checks.inGroup", row.items, fmtNumber)}
            </span>
          )}
        </>
      ),
    },
    {
      key: "cost", header: t("item.costOfOne"), align: "right",
      render: (row) => (
        <>
          <strong>{fmtMoney2(row.cost)}</strong>
          {row.cost_was > 0 && (
            <span className={styles.note}>
              {t("checks.was", { amount: fmtMoney2(row.cost_was) })}
            </span>
          )}
        </>
      ),
    },
    {
      key: "price", header: t("checks.priceNow"), align: "right",
      render: (row) => (
        <>
          <strong>{fmtMoney2(row.price)}</strong>
          <span className={styles.note}>
            {t("checks.margin", { pct: pct(marginOf(row.price, row.cost)) })}
          </span>
        </>
      ),
    },
    {
      key: "new", header: t("checks.newPrice"), align: "right",
      render: (row) => (
        <div className={styles.newPrice}>
          <MoneyInput
            aria-label={t("checks.newPriceOf", { name: nameOf(row) })}
            value={priceOf(row)} fullWidth
            onChange={(n) => setTyped((cur) => ({ ...cur, [row.item_id]: n }))}
          />
          <span className={styles.note}>
            {t("checks.margin", { pct: pct(marginOf(priceOf(row), row.cost)) })}
          </span>
        </div>
      ),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (row) => {
        const next = priceOf(row);
        return (
          <div className={styles.actions}>
            <Button
              busy={busy === row.item_id}
              disabled={busy != null || next <= 0 || next === row.price}
              onClick={() => { void decide(row.item_id, nameOf(row), next, row.price); }}
            >
              {t("checks.use", { price: fmtMoney2(next) })}
            </Button>
            <Button
              tone="secondary" disabled={busy != null}
              onClick={() => { void decide(row.item_id, nameOf(row), null, row.price); }}
            >
              {t("checks.keep", { price: fmtMoney2(row.price) })}
            </Button>
          </div>
        );
      },
    },
  ];

  const register: DataColumn<AtRegister>[] = [
    {
      key: "code", header: t("item.upc"),
      render: (row) => <span className="ds-mono">{row.pos_code}</span>,
    },
    {
      key: "name", header: t("posTx.colItem"),
      render: (row) => (
        <AppLink to={`/price-book/${row.item_id}`} state={BACK}>{row.name}</AppLink>
      ),
    },
    {
      key: "register", header: t("checks.atRegister"), align: "right",
      render: (row) => fmtMoney2(row.register_price),
    },
    {
      key: "price", header: t("checks.inBook"), align: "right",
      render: (row) => <strong>{fmtMoney2(row.price)}</strong>,
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (row) => (
        <>
          <Button
            tone="secondary" size="sm" disabled={busy != null}
            busy={busy === row.item_id}
            onClick={() => {
              void decide(row.item_id, row.name, row.register_price, row.price);
            }}
          >
            {t("checks.takeRegister", { price: fmtMoney2(row.register_price) })}
          </Button>
          {row.items > 1 && (
            <span className={styles.note}>
              {tn("checks.inGroup", row.items, fmtNumber)}
            </span>
          )}
        </>
      ),
    },
  ];
  const shown = pageOf(
    searchRows(atRegister, register, filters.params.q), page, DEFAULT_PAGE_SIZE,
  );

  return (
    <>
      <Section title={t("checks.upTitle")} tip={t("checks.upTip")}>
        <Card>
          <DataTable
            columns={up} rows={costsUp} rowKey={(row) => row.item_id}
            emptyTitle={t("checks.upNone")} emptyBody={t("checks.upNoneBody")}
          />
        </Card>
      </Section>
      {atRegister.length > 0 && (
        <Section title={t("checks.registerTitle")} tip={t("checks.registerTip")}>
          <Card>
            <DataTable
              columns={register} rows={shown.rows} rowKey={(row) => row.item_id}
              emptyTitle={t("checks.upNone")}
              controls={{
                ...filters,
                debounced: (key, value) => { setPage(1); filters.debounced(key, value); },
              }}
              search={atRegister.length > SHORT_LIST ? t("table.search") : undefined}
              page={{ ...shown, onPage: setPage }}
            />
          </Card>
        </Section>
      )}
    </>
  );
}
