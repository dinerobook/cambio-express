import type { InvoiceDetail } from "../api/catalog";
import { formatDate, formatDateTime } from "../lib/datetime";
import { fmtMoney2, fmtNumber, fmtQuantity } from "../lib/formatters";
import {
  isCharge, isNew, isStoreUse, lineAmount, lineFromDetail, type LineDraft,
} from "../lib/invoiceLines";
import { paidWord } from "../lib/invoicePayment";
import {
  Card, DataTable, InfoList, InfoRow, Pill, Section, type DataColumn,
} from "./ui";
import styles from "./InvoiceView.module.css";
import { t, tn, useT } from "../i18n";

// A purchase invoice for someone who may look at Purchases and not
// change them: what came, how many and for how much. The one with the
// boxes is routes/PurchaseInvoiceForm.tsx.

const howMany = (line: LineDraft) => {
  const many = Number(line.quantity) || 0;
  if (isCharge(line) && !line.storeUse) return fmtQuantity(many);
  if (line.unit === "each") return tn("invForm.nPieces", many, fmtQuantity);
  const size = Number(line.caseSize) || 0;
  return size > 0 ? tn("bought.cases", many, fmtQuantity, { units: fmtNumber(size) })
    : tn("invForm.nCases", many, fmtQuantity);
};

export function InvoiceView({ invoice }: { invoice: InvoiceDetail }) {
  useT(); // re-render on a language switch
  const lines = invoice.lines.map(lineFromDetail);
  const columns: DataColumn<LineDraft>[] = [
    {
      key: "item", header: t("posTx.colItem"),
      render: (line) => (
        <span className={styles.item}>
          <strong>{line.name || line.code}</strong>
          {line.name && line.code && <span className="ds-mono ds-muted">{line.code}</span>}
          {isNew(line) && <Pill tone="warning">{t("invForm.newItem")}</Pill>}
          {isStoreUse(line) && <Pill tone="info">{t("invForm.storeUse")}</Pill>}
          {line.sentBack && <Pill tone="warning">{t("bought.sentBack")}</Pill>}
        </span>
      ),
    },
    { key: "quantity", header: t("invForm.quantity"), render: howMany },
    {
      key: "cost", header: t("invForm.cost"), align: "right",
      render: (line) => <span className="ds-mono">{fmtMoney2(line.cost)}</span>,
    },
    {
      key: "total", header: t("invForm.total"), align: "right",
      render: (line) => <span className="ds-mono">{fmtMoney2(lineAmount(line))}</span>,
    },
  ];
  return (
    <>
      <Card>
        <InfoList>
          <InfoRow label={t("invForm.invoiceDate")} value={formatDate(invoice.invoice_date)} />
          <InfoRow label={t("inv.paid")} value={paidWord(invoice)} />
          {invoice.paid_on && (
            <InfoRow label={t("invForm.paidOn")} value={formatDate(invoice.paid_on)} />
          )}
          {invoice.due_date && (
            <InfoRow label={t("inv.dueCsv")} value={formatDate(invoice.due_date)} />
          )}
          {invoice.notes && <InfoRow label={t("inv.notes")} value={invoice.notes} />}
          {invoice.tax !== 0 && (
            <InfoRow label={t("invForm.tax")} value={fmtMoney2(invoice.tax)} money />
          )}
          <InfoRow label={t("inv.colTotal")} value={fmtMoney2(invoice.total)} emphasis />
        </InfoList>
      </Card>
      <Card>
        <Section title={t("invForm.itemsCount", { count: fmtNumber(lines.length) })}>
          <DataTable
            columns={columns} rows={lines} rowKey={(line) => line.key}
            emptyTitle={t("invForm.noItems")}
          />
        </Section>
      </Card>
    </>
  );
}

/** Verified by whom, or still to verify and who entered it. */
export function InvoiceState({ invoice, changed = false }: {
  invoice: InvoiceDetail;
  /** Its boxes say something else than what was verified. */
  changed?: boolean;
}) {
  if (changed || (invoice.verified_at == null && invoice.was_verified)) {
    return <Pill tone="warning">{t("invForm.changedVerifyAgain")}</Pill>;
  }
  if (invoice.verified_at != null) {
    const date = formatDateTime(invoice.verified_at);
    return (
      <Pill tone="success">
        <span>
          <span aria-hidden="true">✓ </span>
          {invoice.verified_by
            ? t("invForm.verifiedBy", { name: invoice.verified_by, date })
            : t("invForm.verifiedOn", { date })}
        </span>
      </Pill>
    );
  }
  return (
    <>
      <Pill tone="warning">{t("inv.toVerify")}</Pill>
      {invoice.entered_by && (
        <>{" "}{t("invForm.enteredBy", { name: invoice.entered_by })}</>
      )}
    </>
  );
}
