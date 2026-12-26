import { useNavigate } from "react-router-dom";

import { fetchStockPage, useStock, type StockRow } from "../api/catalog";
import { useDepartments } from "../api/dayclose";
import { csvMoney } from "../lib/csv";
import { csvTimestamp, formatDate, formatTimestamp } from "../lib/datetime";
import { fmtMoney2, fmtNumber, fmtQuantity } from "../lib/formatters";
import type { ItemArrival } from "../lib/itemForm";
import { hasPermission } from "../lib/permissions";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Button, ButtonLink, Card, Checkbox, DataTable, EmptyState, Field, Input,
  KpiCard, KpiGrid, Pill, Section, Select, type DataColumn,
} from "./ui";
import { t, useT } from "../i18n";

const COUNT = "/price-book/count";

/** Price book → Stock: every item somebody counted, and how many are
 *  left now (the last count, plus what was bought, minus what the
 *  register sold). */
export function StockTab() {
  useT(); // re-render on a language switch
  const navigate = useNavigate();
  const canManage = hasPermission("catalog", "update");
  const filters = useUrlFilterState({
    q: "", department_id: "", low: "", tab: "",
  }, { pageSizeKey: "price-book" });
  const { q, department_id: departmentId, low } = filters.params;
  const listQuery = { q, departmentId, low: low === "1" };
  const stock = useStock({
    ...listQuery, page: filters.page, perPage: filters.perPage,
  });
  const departments = useDepartments();
  const data = stock.data;
  const filtered = Boolean(q || departmentId || low);
  const countButton = (
    <ButtonLink to={COUNT} tone="primary" size="sm">
      {t("count.title")}
    </ButtonLink>
  );

  if (data && data.total === 0 && !filtered) {
    return (
      <Section title={t("pb.tabStock")}>
        <Card>
          <EmptyState
            title={t("stock.none")}
            body={t(canManage ? "stock.noneBody" : "stock.noneView")}
            cta={canManage && (
              <Button onClick={() => navigate(COUNT)}>{t("count.title")}</Button>
            )}
          />
        </Card>
      </Section>
    );
  }

  const columns: DataColumn<StockRow>[] = [
    {
      key: "code", header: t("posTx.colScanCode"),
      render: (s) => <span className="ds-mono">{s.pos_code}</span>,
      csv: (s) => s.pos_code,
    },
    { key: "name", header: t("posTx.colItem"), render: (s) => s.name, csv: (s) => s.name },
    {
      key: "department", header: t("dept.colDepartment"),
      render: (s) => s.department_name || "—", csv: (s) => s.department_name,
    },
    {
      key: "on_hand", header: t("stock.onHand"), align: "right",
      render: (s) => <strong>{fmtQuantity(s.on_hand)}</strong>,
      csv: (s) => s.on_hand,
    },
    {
      key: "low", header: t("stock.colLow"), label: t("stock.colLow"),
      render: (s) => <StockStatus row={s} />,
      csv: (s) => (s.is_low ? t("stock.lowPill") : ""),
    },
    {
      key: "counted", header: t("stock.lastCount"),
      render: (s) => formatTimestamp(s.counted_at),
      csv: (s) => csvTimestamp(s.counted_at),
    },
    {
      key: "value", header: t("stock.value"), align: "right",
      render: (s) => (s.value > 0 ? fmtMoney2(s.value) : "—"),
      csv: (s) => csvMoney(s.value),
    },
  ];

  return (
    <Section
      title={t("pb.tabStock")} tip={t("stock.tip")}
      actions={canManage ? countButton : undefined}
    >
      {data && (
        <KpiGrid>
          <KpiCard
            label={t("stock.kpiValue")} value={fmtMoney2(data.total_value)}
            sub={t(q || departmentId || low ? "stock.kpiValueShown" : "stock.kpiValueSub")}
          />
          <KpiCard
            label={t("stock.kpiLow")} value={fmtNumber(data.low_count)}
            tone={data.low_count > 0 ? "warning" : "neutral"}
            sub={t("stock.kpiLowSub")}
          />
          <KpiCard
            label={t("stock.kpiThrough")}
            value={data.sales_through ? formatDate(data.sales_through) : "—"}
            sub={t("stock.kpiThroughSub")}
          />
        </KpiGrid>
      )}
      <Card>
        <DataTable
          toolbar={(
            <>
              <Field label={t("posTx.search")}>
                <Input
                  type="search" placeholder={t("pb.searchPlaceholder")}
                  value={filters.draft.q ?? q}
                  onChange={(e) => filters.debounced("q", e.target.value)}
                />
              </Field>
              <Field label={t("dept.colDepartment")}>
                <Select
                  value={departmentId}
                  onChange={(e) => filters.setParam("department_id", e.target.value)}
                >
                  <option value="">{t("pb.all")}</option>
                  {(departments.data?.departments ?? []).map((d) => (
                    <option key={d.id} value={d.id}>{d.name}</option>
                  ))}
                </Select>
              </Field>
              <Checkbox
                checked={low === "1"}
                onChange={(on) => filters.setParam("low", on ? "1" : "")}
              >
                {t("stock.onlyLow")}
              </Checkbox>
            </>
          )}
          columns={columns}
          rows={data?.rows}
          rowKey={(s) => s.item_id}
          onRowClick={canManage ? (s) => navigate(`/price-book/${s.item_id}`, {
            state: { back: "/price-book?tab=stock" } satisfies ItemArrival,
          }) : undefined}
          rowLabel={(s) => t("pb.editRow", { name: s.name })}
          isLoading={stock.isLoading}
          isError={stock.isError}
          error={stock.error}
          errorMessage={t("stock.loadFailed")}
          onRetry={() => { void stock.refetch(); }}
          emptyTitle={t(low && !q && !departmentId ? "stock.noneLow" : "pb.noMatch")}
          page={data && {
            page: data.page, totalPages: data.total_pages, total: data.total,
            onPage: filters.setPage,
            perPage: filters.perPage, onPerPage: filters.setPerPage,
          }}
          exportCsv={{
            filename: "stock",
            fetchPage: (page, perPage) =>
              fetchStockPage({ ...listQuery, page, perPage }),
          }}
        />
      </Card>
    </Section>
  );
}

function StockStatus({ row }: { row: StockRow }) {
  // Below nothing: a count or an invoice is wrong, not the shelf.
  if (row.on_hand < 0) return <Pill tone="negative">{t("stock.countAgain")}</Pill>;
  if (row.is_low) return <Pill tone="warning">{t("stock.lowPill")}</Pill>;
  return "—";
}
