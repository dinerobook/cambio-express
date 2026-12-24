import { useTally, type TallyReason, type TallyResponse } from "../api/monthly";
import {
  Alert, AppLink, Card, EmptyState, ErrorState, InfoTip, Loading, Section, Table,
  tdStyle, tdStyleRight, thStyle, thStyleRight,
} from "./ui";
import { StatementTable } from "./StatementTable";
import { apiErrorMessage } from "../lib/api";
import { formatDate } from "../lib/datetime";
import { fmtMoney2 } from "../lib/formatters";
import { reconcileRowLink } from "../lib/reconcile";
import { useT, type MessageKey } from "../i18n";
import styles from "./MonthTally.module.css";

// The month-end tally (Monthly INVARIANTS "Month-end tally"): the money
// the business holds, counted before and after the month, against what
// the P&L says it made. One answer on top; what is on one side only
// under it, each with where to fix it.

const REASONS_WITH_DAY_BOOK = new Set([
  "typed_total", "old_box", "other_cash_in", "other_cash_out",
  "check_deposit", "from_bank", "cash_deposit",
]);
// ``text`` is the name of a daily book column there, not words to read.
const NO_TEXT = new Set(["typed_total", "old_box"]);

/** Signed, so a reason says which way it pulls. */
function signed(n: number): string {
  return n > 0 ? `+${fmtMoney2(n)}` : fmtMoney2(n);
}

function fixLink(r: TallyReason): string | null {
  if (r.transaction_id != null) {
    return reconcileRowLink(r.day, r.text, r.key === "needs_answer" ? "" : "reconciled");
  }
  if (r.day && REASONS_WITH_DAY_BOOK.has(r.key)) return `/daily/edit?date=${r.day}`;
  if (r.key.startsWith("returned_") || r.key.startsWith("paybacks_")) return "/return-checks";
  return null;
}

export function MonthTally({ year, month }: { year: number; month: number }) {
  const t = useT();
  const q = useTally(year, month);
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) {
    return (
      <ErrorState
        message={apiErrorMessage(q.error, t("tally.loadFailed"))}
        onRetry={() => { void q.refetch(); }}
      />
    );
  }
  const d = q.data;
  if (!d.started) {
    return (
      <Card>
        <EmptyState title={t("tally.notStarted")} body={t("tally.notStartedBody")} />
      </Card>
    );
  }
  return (
    <>
      <Verdict d={d} />
      {d.as_of && <Money d={d} />}
      {d.as_of && (
        <Section title={t("tally.pl")}>
          <Card>
            <StatementTable
              empty=""
              rows={[
                { key: "net", name: t("tally.net"), amount: d.net_profit },
                ...(d.taken_out
                  ? [{ key: "out", name: t("tally.takenOut"), amount: -d.taken_out }] : []),
              ]}
              total={Math.round((d.net_profit - d.taken_out) * 100) / 100}
              totalLabel={t("tally.should")}
            />
          </Card>
        </Section>
      )}
      {(d.reasons.length > 0 || d.unexplained !== 0) && (
        <Reasons
          title="tally.reasons" tip="tally.reasonsTip" rows={d.reasons}
          unexplained={d.unexplained}
        />
      )}
      {d.slow.length > 0 && (
        <Reasons title="tally.slow" tip="tally.slowTip" rows={d.slow} />
      )}
    </>
  );
}

function Verdict({ d }: { d: TallyResponse }) {
  const t = useT();
  const title = d.tallies == null ? t("tally.notYet")
    : d.tallies ? t("tally.yes") : t("tally.no", { amount: signed(d.gap) });
  return (
    <Alert tone={d.tallies == null ? "info" : d.tallies ? "success" : "warning"}>
      <strong data-testid="tally-verdict">{title}</strong>
      <InfoTip text={t("tally.tip")} />
      {d.unknown.length > 0 && (
        <ul className={styles.unknown}>
          {d.unknown.map((u) => (
            <li key={`${u.key}:${u.text}`}>
              {u.key === "no_balance" && u.text
                ? t("tally.unknown.no_balanceFor", { name: u.text })
                : t(`tally.unknown.${u.key}` as MessageKey, { name: u.text })}
            </li>
          ))}
        </ul>
      )}
      {!d.final && d.as_of && (
        <div>{t("tally.soFar", { date: formatDate(d.as_of) })}</div>
      )}
    </Alert>
  );
}

function Money({ d }: { d: TallyResponse }) {
  const t = useT();
  const change = (a: number, b: number) => signed(Math.round((b - a) * 100) / 100);
  return (
    <Section title={t("tally.money")} tip={t("tally.moneyTip")}>
      <Card>
        <Table>
          <thead className={styles.stackHead}>
            <tr>
              <th style={thStyle}>{t("tally.colPlace")}</th>
              <th style={thStyleRight}>{t("tally.colStart")}</th>
              <th style={thStyleRight}>{t("tally.colEnd")}</th>
              <th style={thStyleRight}>{t("tally.colChange")}</th>
            </tr>
          </thead>
          <tbody>
            {[
              ...d.places.map((p) => ({
                ...p, name: t(`tally.place.${p.key}` as MessageKey), own: false,
              })),
              { key: "own", name: t("tally.own"), opening: d.opening, closing: d.closing, own: true },
            ].map((p) => (
              <tr key={p.key} className={`${styles.stackRow} ${p.own ? styles.own : ""}`}>
                <td style={tdStyle}>{p.name}</td>
                {([
                  ["tally.colStart", fmtMoney2(p.opening)],
                  ["tally.colEnd", fmtMoney2(p.closing)],
                  ["tally.colChange", change(p.opening, p.closing)],
                ] as [MessageKey, string][]).map(([label, value]) => (
                  <td key={label} style={tdStyleRight} className={styles.amount} data-label={t(label)}>
                    {value}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </Table>
      </Card>
    </Section>
  );
}

function Reasons({ title, tip, rows, unexplained = 0 }: {
  title: MessageKey; tip: MessageKey; rows: TallyReason[]; unexplained?: number;
}) {
  const t = useT();
  return (
    <Section title={t(title)} tip={t(tip)}>
      <Card>
        <Table>
          <thead>
            <tr>
              <th style={thStyle}>{t("tally.colWhat")}</th>
              <th style={thStyleRight}>{t("tally.colAmount")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, n) => {
              const label = t(`tally.r.${r.key}` as MessageKey);
              const link = fixLink(r);
              const detail = [
                r.day ? formatDate(r.day) : "", NO_TEXT.has(r.key) ? "" : r.text,
              ].filter(Boolean).join(" · ");
              return (
                <tr key={`${r.key}:${r.transaction_id ?? ""}:${r.day ?? ""}:${n}`}>
                  <td style={tdStyle}>
                    {link ? <AppLink to={link}>{label}</AppLink> : label}
                    {detail && <span className={styles.detail}>{detail}</span>}
                  </td>
                  <td style={tdStyleRight} className={styles.amount}>{signed(r.amount)}</td>
                </tr>
              );
            })}
            {unexplained !== 0 && (
              <tr className={styles.own}>
                <td style={tdStyle}>{t("tally.unexplained")}</td>
                <td style={tdStyleRight} className={styles.amount}>{signed(unexplained)}</td>
              </tr>
            )}
          </tbody>
        </Table>
      </Card>
    </Section>
  );
}
