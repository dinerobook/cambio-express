import { useNavigate } from "react-router-dom";

import {
  BATCH_STATUS_TONES,
  batchStatusLabel,
  fetchBatchesPage,
  useBatches,
  type BatchRow,
  type BatchSort,
} from "../api/batches";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { csvMoney } from "../lib/csv";
import { csvDate, formatDate } from "../lib/datetime";
import { DataTable, Pill, type CsvColumn, type DataColumn } from "./ui";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import styles from "../routes/Batches.module.css";
import { useT, type Translate } from "../i18n";

// Every ACH batch, typed or made by the ACH calendar: Reconcile's ACH
// batches tab, and the /batches page for someone who may read batches
// but not the bank. Pulls are answered on Reconcile's own rows; this
// is the record. Variance is red when the batch under-paid the
// transfer ledger, green when it matched or over-paid.

// Built during render so the headings follow the language.
function batchColumns(t: Translate): DataColumn<BatchRow>[] {
  return [
  {
    key: "date", header: t("transfer.date"), sortKey: "ach_date", sortFirst: "desc",
    kind: "date", render: (r) => formatDate(r.ach_date),
    csv: (r) => csvDate(r.ach_date),
  },
  { key: "company", header: t("transfer.company"), sortKey: "company", render: (r) => r.company,
    csv: (r) => r.company },
  {
    key: "ref", header: t("batch.reference"), sortKey: "batch_ref",
    render: (r) => <span className="ds-mono">{r.batch_ref}</span>,
    csv: (r) => r.batch_ref,
  },
  {
    key: "amount", header: t("batch.achAmount"), align: "right", sortKey: "ach_amount", sortFirst: "desc",
    render: (r) => <span className="ds-mono">{fmtMoney2(r.ach_amount)}</span>,
    csv: (r) => csvMoney(r.ach_amount),
  },
  {
    key: "transfers", header: t("batch.transfers"),
    render: (r) => (
      <span>
        <span className="ds-mono">{fmtMoney2(r.transfers_total)}</span>
        <span className={styles.transferCount}>({fmtNumber(r.transfer_count)})</span>
        {r.card_credit > 0 && (
          <span className={styles.cardCredit}>
            {t("batch.cardCreditInline", { amount: fmtMoney2(-r.card_credit) })}
          </span>
        )}
        {r.payout_credit > 0 && (
          <span className={styles.cardCredit}>
            {t("batch.payoutCreditInline", { amount: fmtMoney2(-r.payout_credit) })}
          </span>
        )}
      </span>
    ),
    csv: (r) => csvMoney(r.transfers_total),
  },
  {
    key: "variance", header: t("batch.variance"),
    render: (r) => (
      <span className={r.variance < 0 ? styles.varianceNeg : styles.variancePos}>
        {r.variance >= 0 ? "+" : ""}{fmtMoney2(r.variance)}
      </span>
    ),
    csv: (r) => csvMoney(r.variance),
  },
  {
    key: "status", header: t("transfer.status"), sortKey: "status",
    render: (r) => <Pill tone={BATCH_STATUS_TONES[r.status] ?? "neutral"}>{batchStatusLabel(r.status)}</Pill>,
    csv: (r) => batchStatusLabel(r.status),
  },
  ];
}

/** The parts of the Transfers cell, one per CSV column. */
function csvExtras(t: Translate): CsvColumn<BatchRow>[] {
  return [
    { header: t("batch.transferCount"), csv: (r) => r.transfer_count },
    { header: t("batch.cardCredit"), csv: (r) => csvMoney(r.card_credit) },
    { header: t("batch.payoutCredit"), csv: (r) => csvMoney(r.payout_credit) },
  ];
}

export function BatchesTable() {
  const t = useT();
  const navigate = useNavigate();
  const filters = useUrlFilterState({ q: "" }, {
    pageSizeKey: "batches",
    defaultSort: { key: "ach_date", direction: "desc" },
  });
  const sort = filters.sort!;
  const listQuery = { sort: sort.key as BatchSort, direction: sort.direction, q: filters.params.q };
  const { data, isLoading, isError, error, refetch } = useBatches({
    ...listQuery, page: filters.page, perPage: filters.perPage,
  });
  return (
    <DataTable
      columns={batchColumns(t)}
      rows={data?.rows}
      rowKey={(r) => r.id}
      onRowClick={(r) => navigate(`/batches/${r.id}/edit`)}
      rowLabel={(r) => t("batch.open", { ref: r.batch_ref })}
      isLoading={isLoading} isError={isError} error={error}
      onRetry={() => { void refetch(); }}
      emptyTitle={t("batch.empty")}
      controls={filters} search={t("batch.search")}
      sort={sort}
      page={data && {
        page: data.page ?? 1, totalPages: data.total_pages ?? 1,
        total: data.total ?? data.rows?.length ?? 0,
        onPage: filters.setPage,
        perPage: filters.perPage, onPerPage: filters.setPerPage,
      }}
      exportCsv={{
        filename: "ach-batches",
        fetchPage: (page, perPage) => fetchBatchesPage({ ...listQuery, page, perPage }),
        extraColumns: csvExtras(t),
      }}
    />
  );
}
