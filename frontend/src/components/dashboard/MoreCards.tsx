import type {
  ClockedInRow, DashboardBankAccount, DashboardBatchRow, DashboardSummary, DashboardTransferRow,
  HourlyBlock, PurchasesBlock, TodayTransferRow,
} from "../../api/dashboard";
import { BATCH_STATUS_TONES, batchStatusLabel } from "../../api/batches";
import { TRANSFER_STATUS_TONES } from "../../api/transfers";
import { useT } from "../../i18n";
import {
  formatDateTime, formatShortDate, formatTime, hourSlotLabels,
} from "../../lib/datetime";
import { fmtMoney2, fmtNumber } from "../../lib/formatters";
import { statusLabel } from "../../lib/transferKinds";
import { MoneyChart } from "../MoneyChart";
import TransferKindPill from "../TransferKindPill";
import {
  AppLink, ButtonLink, Card, Empty, KpiCard, Pill, Section, Table, fontSize, space, tdStyle,
  thStyle, tokens, type PillTone,
} from "../ui";
import { DashCard } from "./DashCard";
import styles from "./dashboard.module.css";

// The cards a person can add to their own Dashboard, and the ones of
// someone without the store's numbers (`../../routes/Dashboard.tsx`).

export function PurchasesCard({ purchases: p }: { purchases: PurchasesBlock }) {
  const t = useT();
  return (
    <DashCard
      title={t("dash.purchases30")} figure={fmtMoney2(p.d30)}
      note={
        <AppLink
          to={p.open_count > 0 ? "/purchase-invoices?tab=not_paid" : "/purchase-invoices"}
          className="ds-link" style={{ color: tokens.accent }}
        >
          {p.open_count > 0
            ? t("dash.openInvoices", {
                count: fmtNumber(p.open_count), total: fmtMoney2(p.open_total),
              })
            : t("dash.allInvoicesPaid")}
        </AppLink>
      }
    />
  );
}

export function ClockedInCard({ people }: { people: ClockedInRow[] }) {
  const t = useT();
  return (
    <DashCard title={t("dash.clockedInNow")} figure={fmtNumber(people.length)}>
      {people.length > 0 && (
        <div className={styles.names}>
          {people.map((c) => (
            <Pill key={`${c.name}-${c.clock_in_at}`} tone="accent">
              {c.name}
              {c.clock_in_at ? ` · ${t("dash.since", { time: formatTime(c.clock_in_at) })}` : ""}
            </Pill>
          ))}
        </div>
      )}
      <AppLink to="/admin/timeclock" className={`ds-link ${styles.open}`}>
        {t("dash.openTimeClock")}
      </AppLink>
    </DashCard>
  );
}

/** Each balance says its own date: the bank sync brings transactions,
 *  not balances. */
export function BankCard({ accounts }: { accounts: DashboardBankAccount[] }) {
  const t = useT();
  return (
    <DashCard
      title={t("dash.bankAccounts")}
      actions={<ButtonLink to="/bank" tone="secondary" size="sm">{t("common.viewAll")}</ButtonLink>}
    >
      {accounts.length === 0 ? <Empty>{t("dash.noBank")}</Empty> : (
        <ul className={styles.accounts}>
          {accounts.map((a) => (
            <li key={a.id}>
              <div>
                <strong>
                  {a.display_name || t("dash.account")}
                  {a.last4 ? ` ••${a.last4}` : ""}
                </strong>
                <small>{a.institution_name || "—"}</small>
              </div>
              <div>
                <span className="ds-mono">{fmtMoney2(a.last_balance)}</span>
                <small>
                  {a.last_balance_as_of
                    ? t("bank.asOf", { date: formatDateTime(a.last_balance_as_of) })
                    : t("bank.notRefreshed")}
                </small>
              </div>
            </li>
          ))}
        </ul>
      )}
    </DashCard>
  );
}

/** For someone without the store's numbers: the last day's sales. */
export function StoreSalesCard({ date, amount }: { date: string; amount: number }) {
  const t = useT();
  return (
    <KpiCard
      label={t("dash.storeSalesOn", { date: formatShortDate(date) })}
      value={fmtMoney2(amount)}
      sub={
        <AppLink to="/store-book" className="ds-link" style={{ color: tokens.accent }}>
          {t("dash.openDailyBook")}
        </AppLink>
      }
    />
  );
}

export function HourlySalesCard({ hourly: h }: { hourly: HourlyBlock }) {
  const t = useT();
  return (
    <DashCard
      title={t("dash.hourlySales")} figure={fmtMoney2(h.current_total)}
      note={<>
        <span>{formatShortDate(h.current_date)}</span>
        {h.previous_total != null && (
          <span>{t("dash.prevTotal", { amount: fmtMoney2(h.previous_total) })}</span>
        )}
      </>}
    >
      <MoneyChart
        label={t("dash.hourlySales")}
        name={t("dash.currentOn", { date: formatShortDate(h.current_date) })}
        labels={hourSlotLabels(h.slots, h.current_date)} data={h.current}
        previous={h.previous && {
          name: t("dash.previousOn", { date: formatShortDate(h.previous_date ?? "") }),
          data: h.previous,
        }}
      />
    </DashCard>
  );
}

export function DepartmentsCard({ top }: { top: NonNullable<DashboardSummary["top_departments"]> }) {
  const t = useT();
  return (
    <Section title={t("dash.departmentSales", { date: formatShortDate(top.date) })}>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(min(200px, 100%), 1fr))",
          gap: space.lg,
        }}
      >
        {top.rows.map((dept) => (
          <Card key={dept.name}>
            <div style={{ fontWeight: 600, marginBottom: space.sm }}>
              {dept.name}
            </div>
            <div style={{ fontFamily: tokens.fontMono, fontSize: "1.4rem" }}>
              {fmtMoney2(dept.amount)}
            </div>
          </Card>
        ))}
      </div>
    </Section>
  );
}

export function RecentTransfersCard({ rows }: { rows: DashboardTransferRow[] }) {
  const t = useT();
  return (
    <Card>
      <Section
        title={t("dash.recentTransfers")}
        actions={<ButtonLink to="/transfers" tone="secondary" size="sm">{t("common.viewAll")}</ButtonLink>}
      >
        <Table>
          <thead>
            <tr>
              {[
                t("transfer.date"), t("transfer.sender"), t("transfer.company"),
                t("dash.amount"), t("transfer.status"),
              ].map((h) => (
                <th key={h} style={thStyle}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td style={tdStyle}>{formatShortDate(row.send_date)}</td>
                <td style={tdStyle}>{row.sender_name}</td>
                <td style={tdStyle}>{row.company}</td>
                <td style={{ ...tdStyle, fontFamily: tokens.fontMono }}>
                  {fmtMoney2(row.send_amount)}
                </td>
                <td style={tdStyle}>
                  <StatusPill
                    value={row.status} text={statusLabel(row.status)}
                    tones={TRANSFER_STATUS_TONES}
                  />
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td
                  colSpan={5}
                  style={{
                    ...tdStyle,
                    textAlign: "center",
                    color: tokens.textMuted,
                  }}
                >
                  {t("dash.noTransfers")}
                </td>
              </tr>
            )}
          </tbody>
        </Table>
      </Section>
    </Card>
  );
}

export function RecentBatchesCard({ rows }: { rows: DashboardBatchRow[] }) {
  const t = useT();
  return (
    <Card>
      <Section
        title={t("dash.recentBatches")}
        actions={<ButtonLink to="/batches" tone="secondary" size="sm">{t("common.viewAll")}</ButtonLink>}
      >
        <Table>
          <thead>
            <tr>
              {[
                t("transfer.date"), t("transfer.company"), t("batch.achAmount"),
                t("batch.variance"), t("transfer.status"),
              ].map((h) => (
                <th key={h} style={thStyle}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((b) => (
              <tr key={b.id}>
                <td style={tdStyle}>{formatShortDate(b.ach_date)}</td>
                <td style={tdStyle}>{b.company}</td>
                <td style={{ ...tdStyle, fontFamily: tokens.fontMono }}>
                  {fmtMoney2(b.ach_amount)}
                </td>
                <td style={tdStyle}>
                  {fmtMoney2(b.variance)}
                </td>
                <td style={tdStyle}>
                  <StatusPill
                    value={b.status} text={batchStatusLabel(b.status)}
                    tones={BATCH_STATUS_TONES}
                  />
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td
                  colSpan={5}
                  style={{
                    ...tdStyle,
                    textAlign: "center",
                    color: tokens.textMuted,
                  }}
                >
                  {t("dash.noBatches")}
                </td>
              </tr>
            )}
          </tbody>
        </Table>
      </Section>
    </Card>
  );
}

/** A person's own day of work, with what it came to. */
export function TodayTransfersCard({ rows, totals }: {
  rows: TodayTransferRow[];
  totals: DashboardSummary["totals"];
}) {
  const t = useT();
  return (
    <Section
      title={t("dash.todayTransfers")}
      actions={
        <ButtonLink to="/transfers/new" tone="primary" size="sm">
          {t("transfer.newButton")}
        </ButtonLink>
      }
    >
      <Card>
        <Table>
          <thead>
            <tr>
              {[
                t("dash.time"),
                t("transfer.sender"),
                t("transfer.company"),
                t("dash.amount"),
                t("transfer.fee"),
                t("transfer.recipient"),
                t("transfer.country"),
                t("transfer.confirmNumber"),
                t("transfer.status"),
                "",
              ].map((h, i) => (
                <th key={i} style={thStyle}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td style={tdStyle}>
                  {row.created_at ? formatTime(row.created_at) : "—"}
                </td>
                <td style={tdStyle}>{row.sender_name}</td>
                <td style={tdStyle}>{row.company}</td>
                <td style={{ ...tdStyle, fontFamily: tokens.fontMono }}>
                  {fmtMoney2(row.send_amount)}{" "}
                  <TransferKindPill
                    serviceType={row.service_type}
                    paymentMethod={row.payment_method}
                  />
                </td>
                <td style={{ ...tdStyle, fontFamily: tokens.fontMono }}>
                  {fmtMoney2(row.fee)}
                </td>
                <td style={tdStyle}>{row.recipient_name || "—"}</td>
                <td style={tdStyle}>{row.country || "—"}</td>
                <td style={tdStyle}>{row.confirm_number || "—"}</td>
                <td style={tdStyle}>
                  <StatusPill
                    value={row.status} text={statusLabel(row.status)}
                    tones={TRANSFER_STATUS_TONES}
                  />
                </td>
                <td style={tdStyle}>
                  <AppLink
                    to={`/transfers/${row.id}/edit`}
                    className="ds-link"
                    style={{ color: tokens.accent, fontSize: fontSize.sm }}
                  >
                    {t("transfer.edit")}
                  </AppLink>
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td
                  colSpan={10}
                  style={{
                    ...tdStyle,
                    textAlign: "center",
                    color: tokens.textMuted,
                    padding: `${space.xl} 0`,
                  }}
                >
                  {t("dash.nothingToday")}
                </td>
              </tr>
            )}
          </tbody>
        </Table>
      </Card>
      {totals && totals.count > 0 && (
        <Card>
          <div
            style={{
              display: "flex",
              gap: space["2xl"],
              flexWrap: "wrap",
              alignItems: "center",
            }}
          >
            <div>
              <span style={{ color: tokens.textMuted, fontSize: fontSize.sm }}>
                {t("dash.todayTotalSent")}
              </span>{" "}
              <strong style={{ fontFamily: tokens.fontMono }}>
                {fmtMoney2(totals.sent)}
              </strong>
            </div>
            {totals.paid_out > 0 && (
              <div>
                <span style={{ color: tokens.textMuted, fontSize: fontSize.sm }}>
                  {t("dash.paidOut")}
                </span>{" "}
                <strong style={{ fontFamily: tokens.fontMono }}>
                  {fmtMoney2(totals.paid_out)}
                </strong>
              </div>
            )}
            <div>
              <span style={{ color: tokens.textMuted, fontSize: fontSize.sm }}>
                {t("dash.feesCollected")}
              </span>{" "}
              <strong style={{ fontFamily: tokens.fontMono }}>
                {fmtMoney2(totals.fees)}
              </strong>
            </div>
            <div>
              <span style={{ color: tokens.textMuted, fontSize: fontSize.sm }}>
                {t("dash.transfersLabel")}
              </span>{" "}
              <strong>{fmtNumber(totals.count)}</strong>
            </div>
          </div>
        </Card>
      )}
    </Section>
  );
}

/** A stored status's pill: the tone comes from the stored (English)
 *  value, the words from its label in the person's language. */
function StatusPill({
  value, text, tones,
}: { value: string | null; text: string; tones: Record<string, PillTone> }) {
  return <Pill tone={(value && tones[value]) || "neutral"}>{text}</Pill>;
}
