
import type {
  ReceiptRow, RegisterActivityBlock,
} from "../api/dashboard";
import { AppLink,
  Card, KpiCard, KpiGrid, Pill, Section, tokens,
} from "./ui";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { cashierLabel } from "../api/posimport";
import { REGISTER_CLOCK, formatShortDate, formatTimestamp } from "../lib/datetime";
import styles from "./RegisterActivity.module.css";
import { useT } from "../i18n";

// What the register did (D-4) — the numbers a manager scans for
// trouble. Shared by the admin and employee dashboards; a cashier
// seeing the void count on their own shift should not have to ask.
//
// The block renders nothing at all when the store's register has never
// sent a transaction: an empty "0 receipts" panel would read as a
// broken register rather than as "you key your book by hand".

export function RegisterActivityTiles({
  register,
}: {
  register: RegisterActivityBlock | null;
}) {
  const t = useT();
  if (!register) return null;
  const hasFuel = register.fuel_gallons > 0 || register.fuel_sales > 0;
  return (
    <KpiGrid>
      <KpiCard
        label={t("register.receipts")}
        value={fmtNumber(register.receipts)}
        sub={
          <AppLink
            to={`/transactions?start=${register.date}&end=${register.date}`}
            className="ds-link" style={{ color: tokens.accent }}
          >
            {register.is_today ? t("register.today") : formatShortDate(register.date)} →
          </AppLink>
        }
      />
      <KpiCard
        label={t("register.totalRung")}
        value={fmtMoney2(register.total_rung)}
        tone="positive"
      />
      <KpiCard
        label={t("register.voidedTickets")}
        value={fmtNumber(register.voided_tickets)}
        sub={
          register.voided_tickets > 0 ? (
            <AppLink
              to={`/transactions?tab=void&start=${register.date}&end=${register.date}`}
              className="ds-link"
              style={{ color: tokens.accent }}
            >
              {t("register.reviewThem")}
            </AppLink>
          ) : t("register.none")
        }
        tone={register.voided_tickets > 0 ? "warning" : "positive"}
      />
      <KpiCard
        label={t("register.refunds")}
        value={fmtNumber(register.refunds)}
        tone={register.refunds > 0 ? "warning" : "positive"}
      />
      {hasFuel && (
        <>
          <KpiCard
            label={t("register.fuelGallons")}
            value={register.fuel_gallons.toLocaleString(undefined, {
              maximumFractionDigits: 2,
            })}
          />
          <KpiCard
            label={t("register.fuelSales")}
            value={fmtMoney2(register.fuel_sales)}
            tone="positive"
          />
        </>
      )}
    </KpiGrid>
  );
}

export function RecentReceipts({ receipts }: { receipts: ReceiptRow[] }) {
  const t = useT();
  if (receipts.length === 0) return null;
  return (
    <Section
      title={t("register.latestReceipts")}
      actions={
        <AppLink to="/transactions" className="ds-link"
          style={{ color: tokens.accent }}
        >
          {t("register.allTransactions")}
        </AppLink>
      }
    >
      <div className={styles.grid}>
        {receipts.map((r) => (
          <AppLink
            key={r.id}
            to={`/transactions/${r.id}`}
            className={styles.receiptLink}
          >
            <Card className={styles.receipt}>
              <div className={styles.receiptHead}>
                <span className={styles.receiptNo}>
                  {r.transaction_no || `#${r.id}`}
                </span>
                {r.kind === "void"
                  ? <Pill tone="warning">{t("register.void")}</Pill>
                  : r.has_voided_line && <Pill tone="warning">{t("posTx.voidedItem")}</Pill>}
              </div>
              <dl className={styles.receiptBody}>
                <div className={styles.receiptRow}>
                  <dt>{t("transfer.cashier")}</dt>
                  <dd>{cashierLabel(r.cashier_id, r.cashier_name)}</dd>
                </div>
                <div className={styles.receiptRow}>
                  <dt>{t("register.register")}</dt>
                  <dd>{r.register_id || "—"}</dd>
                </div>
                <div className={styles.receiptRow}>
                  <dt>{t("transfer.total")}</dt>
                  <dd className={styles.receiptTotal}>
                    {fmtMoney2(r.total)}
                  </dd>
                </div>
              </dl>
              <div className={styles.receiptFoot}>
                {r.ended_at
                  ? formatTimestamp(r.ended_at, REGISTER_CLOCK)
                  : formatShortDate(r.business_date)}
              </div>
            </Card>
          </AppLink>
        ))}
      </div>
    </Section>
  );
}
