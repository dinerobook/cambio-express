import { useState } from "react";

import { useItemPurchases, type ItemPurchase } from "../api/catalog";
import { formatDate } from "../lib/datetime";
import { fmtMoney2, fmtQuantity } from "../lib/formatters";
import { useDebouncedValue } from "../lib/useDebouncedValue";
import { useLocalFilters } from "../lib/useLocalFilters";
import {
  AppLink, Card, DataTable, Pill, type DataColumn,
} from "./ui";
import { t, tn, useT } from "../i18n";

/** Every time the store bought an item: when, from whom, how many and
 *  what one came to. */
export function ItemPurchases({ itemId }: { itemId: number }) {
  useT(); // re-render on a language switch
  const [page, setPage] = useState(1);
  const filters = useLocalFilters({ q: "" });
  const bought = useItemPurchases(itemId, page, useDebouncedValue(filters.params.q.trim()));
  // Other words are another list, from its first page.
  const controls = {
    ...filters,
    debounced: (key: "q", value: string) => { setPage(1); filters.debounced(key, value); },
  };
  const columns: DataColumn<ItemPurchase>[] = [
    { key: "date", header: t("inv.colDate"), kind: "date", render: (p) => formatDate(p.invoice_date) },
    { key: "vendor", header: t("inv.colVendor"), render: (p) => p.vendor_name },
    {
      key: "number", header: t("inv.colNumber"),
      render: (p) => (
        <AppLink to={`/purchase-invoices/${p.invoice_id}`} fallback="text">
          {p.invoice_number}
        </AppLink>
      ),
    },
    {
      key: "quantity", header: t("bought.colBought"),
      render: (p) => (
        <>
          {p.buy_unit === "case"
            ? tn("bought.cases", p.quantity, fmtQuantity, {
              units: fmtQuantity(p.units_per_case),
            })
            : fmtQuantity(p.quantity)}
          {p.is_return && <>{" "}<Pill tone="warning">{t("bought.sentBack")}</Pill></>}
          {/* Not checked with the paper, or changed since. */}
          {p.to_verify && <>{" "}<Pill tone="warning">{t("inv.toVerify")}</Pill></>}
        </>
      ),
    },
    {
      key: "one", header: t("item.costOfOne"), align: "right",
      render: (p) => fmtMoney2(p.cost_of_one),
    },
    {
      key: "total", header: t("invForm.total"), align: "right",
      render: (p) => fmtMoney2(p.is_return ? -p.line_total : p.line_total),
    },
  ];
  return (
    <Card>
      <DataTable
        columns={columns}
        rows={bought.data?.rows}
        rowKey={(p) => p.id}
        isLoading={bought.isLoading}
        isError={bought.isError}
        error={bought.error}
        errorMessage={t("bought.loadFailed")}
        onRetry={() => { void bought.refetch(); }}
        controls={controls} search={t("bought.search")}
        emptyTitle={t("bought.none")}
        emptyBody={t("bought.noneBody")}
        page={bought.data && {
          page: bought.data.page, totalPages: bought.data.total_pages,
          total: bought.data.total, onPage: setPage,
        }}
      />
    </Card>
  );
}
