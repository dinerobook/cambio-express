import { useState } from "react";
import { useNavigate } from "react-router-dom";

import {
  fetchItemMovementPage, ITEM_MOVEMENT_MAX_DAYS, listErrorMessage,
  TRANSACTIONS_MAX_DAYS, useItemMovement, type ItemMovement as ItemMovementData,
} from "../api/posimport";
import { csvMoney } from "../lib/csv";
import {
  Card, DataTable, Field, InfoTip, Input,
  KpiCard, KpiGrid, PageHeader, PageShell, Pill,
  Section, tokens, type DataColumn,
} from "../components/ui";
import { RegisterRangeField } from "../components/RegisterRangeField";
import { canAccess } from "../lib/access";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { daysAgoIso, toIsoDate } from "../lib/datetime";
import {
  LONG_LIST_PRESETS, rangeDays, rangeLabel, rangeProblem, type IsoRange,
} from "../lib/dateRanges";
import { PageCrumbs } from "../components/PageCrumbs";
import { t, useT } from "../i18n";

// /app/store-reports/item-movement (G-2) — per-item quantity +
// dollars over a date range from the booked Gilbarco journal
// data. Top sellers first; a returned item is taken off. Populates as
// business days book (automatically once the store computer is
// connected and every register department is on the chart of
// accounts). A row opens the Transactions Items view on that scan
// code, so every sale of it can be read.

type MovementRow = ItemMovementData["rows"][number];

const MONO = { fontFamily: tokens.fontMono };
const ITEMS_PATH = "/transactions/items";

// Built during render so the headings follow a language switch.
const columns = (): DataColumn<MovementRow>[] => [
  { key: "code", header: t("posTx.colScanCode"), render: (r) => <span style={MONO}>{r.pos_code}</span>,
    csv: (r) => r.pos_code },
  { key: "item", header: t("posTx.colItem"), render: (r) => r.description || "—", csv: (r) => r.description },
  { key: "qty", header: t("posTx.colQty"), align: "right", render: (r) => <span style={MONO}>{fmtNumber(r.quantity)}</span>,
    csv: (r) => r.quantity },
  { key: "dollars", header: t("move.colDollars"), align: "right", render: (r) => <span style={MONO}>{fmtMoney2(r.amount)}</span>,
    csv: (r) => csvMoney(r.amount) },
  { key: "avg", header: t("move.colAvg"), align: "right", render: (r) => <span style={MONO}>{fmtMoney2(r.avg_price)}</span>,
    csv: (r) => csvMoney(r.avg_price) },
  {
    key: "flags", header: "", label: "", csvHeader: t("move.inPriceBook"),
    render: (r) => (!r.in_price_book ? <Pill tone="warning">{t("move.notInPriceBook")}</Pill> : null),
    csv: (r) => (r.in_price_book ? t("move.yes") : t("move.no")),
  },
];

/** The Items view's range for this one: the same days, or its last
 *  92 when it is longer (the Items view reads at most that many). */
function itemsRange(r: IsoRange): IsoRange {
  if (rangeDays(r) <= TRANSACTIONS_MAX_DAYS) return r;
  const [y, m, d] = r.to.split("-").map(Number);
  return { from: toIsoDate(new Date(y, m - 1, d - (TRANSACTIONS_MAX_DAYS - 1))), to: r.to };
}

export default function ItemMovement() {
  useT(); // re-render on a language switch
  const navigate = useNavigate();
  const [defaults] = useState(() => ({
    start: daysAgoIso(6), end: daysAgoIso(0),
  }));
  const filters = useUrlFilterState({
    q: "", start: defaults.start, end: defaults.end,
  }, { pageSizeKey: "item-movement" });
  const listQuery = {
    start: filters.params.start,
    end: filters.params.end,
    q: filters.params.q,
  };
  // A range the server would refuse is the Dates field's error, and
  // nothing is asked for until it is fixed.
  const rangeError = rangeProblem(
    { from: listQuery.start, to: listQuery.end }, ITEM_MOVEMENT_MAX_DAYS,
  );
  const movement = useItemMovement({
    ...listQuery, page: filters.page, perPage: filters.perPage,
  }, !rangeError);
  const data = rangeError ? undefined : movement.data;
  const canOpenItems = canAccess(ITEMS_PATH);

  function openItem(r: MovementRow) {
    const range = itemsRange({ from: listQuery.start, to: listQuery.end });
    const qs = new URLSearchParams({ q: r.pos_code, start: range.from, end: range.to });
    void navigate(`${ITEMS_PATH}?${qs.toString()}`);
  }

  return (
    <PageShell maxWidth="72rem">
      <PageCrumbs current={t("move.title")} />
      <PageHeader
        title={
          <>
            {t("move.title")}
            <InfoTip text={t("move.tip")} />
          </>
        }
        subtitle={t("move.subtitle")}
      />

      <div className="ds-filter-bar">
        <Field label={t("posTx.search")}>
          <Input
            type="search"
            placeholder={t("move.searchPlaceholder")}
            value={filters.draft.q ?? filters.params.q}
            onChange={(e) => filters.debounced("q", e.target.value)}
          />
        </Field>
        <RegisterRangeField
          start={filters.params.start} end={filters.params.end}
          onChange={(start, end) => filters.setParams({ start, end })}
          error={rangeError}
          presets={LONG_LIST_PRESETS} maxDays={ITEM_MOVEMENT_MAX_DAYS}
        />
      </div>

      {data && (
        <KpiGrid>
          <KpiCard
            label={t("move.itemsSold")}
            value={fmtNumber(data.total)}
            sub={rangeLabel({ from: data.start, to: data.end })}
          />
          <KpiCard
            label={t("move.units")}
            value={fmtNumber(data.total_quantity)}
          />
          <KpiCard
            label={t("move.colDollars")}
            value={fmtMoney2(data.total_amount)}
            tone="positive"
          />
        </KpiGrid>
      )}

      <Section title={t("posTx.items")}>
        <Card>
          <DataTable
            columns={columns()}
            rows={rangeError ? [] : data?.rows}
            rowKey={(r) => r.pos_code}
            onRowClick={canOpenItems ? openItem : undefined}
            rowLabel={(r) => t("move.openItem", { item: r.description || r.pos_code })}
            isLoading={!rangeError && movement.isLoading}
            isError={!rangeError && movement.isError} error={movement.error}
            onRetry={() => { void movement.refetch(); }}
            errorMessage={listErrorMessage(movement.error, t("move.loadFailed"))}
            emptyTitle={rangeError || t("move.empty")}
            emptyBody={rangeError ? undefined : t("move.emptyBody")}
            page={data && {
              page: data.page, totalPages: data.total_pages, total: data.total,
              onPage: filters.setPage,
              perPage: filters.perPage, onPerPage: filters.setPerPage,
            }}
            exportCsv={{
              filename: `item-movement-${listQuery.start}-to-${listQuery.end}`,
              fetchPage: (page, perPage) => fetchItemMovementPage({ ...listQuery, page, perPage }),
            }}
          />
        </Card>
      </Section>
    </PageShell>
  );
}
