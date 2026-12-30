import { useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import { useSessionStatus } from "../api/account";
import {
  countBankLine, deleteRetailPLEntry, useRetailPL, useRetailPLEntries,
  type RetailPL as RetailPLData, type RetailPLEntry, type RetailPLFuel,
  type RetailPLLeftOut, type RetailPLLine,
} from "../api/retailPl";
import { DayLinks } from "../components/DayLinks";
import { RetailPLEntryForm } from "../components/RetailPLEntryForm";
import { RetailPLFigureForm, type ChangedFigure } from "../components/RetailPLFigureForm";
import { StatementTable, type StatementRow } from "../components/StatementTable";
import { apiErrorMessage } from "../lib/api";
import { entryKindName } from "../lib/retailPl";
import { formatDate, formatMonthYear, shiftMonth, todayIso } from "../lib/datetime";
import {
  monthRange, presetRange, rangeLabel, rangeProblem, wholeMonth, type IsoRange,
} from "../lib/dateRanges";
import { canAccess, canDo } from "../lib/access";
import { fmtMoney2, fmtNumber, fmtQuantity } from "../lib/formatters";
import {
  Alert, AppLink, Button, Card, ConfirmDelete, DateRangePicker, Disclosure,
  Empty, ErrorState, KpiCard, KpiGrid, PageHeader, PageShell, PageSkeleton,
  PeriodStepper, RowActions, Section, Table, tdStyle, tdStyleRight, thStyle, thStyleRight,
  useToast,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { en } from "../i18n/en";
import { t, tn, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";
import styles from "./RetailPL.module.css";

// Retail P&L at /app/retail-pl?from=YYYY-MM-DD&to=YYYY-MM-DD (this
// month when the address names no days). Worked out by the server from
// the Daily book, the vendor and fuel invoices, the
// bank and what people type here (api/Modules/RetailPL/CLAUDE.md).
//
// A store that never reconciles reads the same whole statement: what
// nobody counted is said in one calm sentence, never shown as a loss.
// A figure that fills itself is never locked: Change types over it for
// the month (owner, 2026-12-22).

const isoDay = /^\d{4}-\d{2}-\d{2}$/;
/** The longest period the server reads: a leap year. */
const MAX_DAYS = 366;
const cents = (n: number) => fmtMoney2(n / 100);

/** A source's own line has no name of the store's. */
const OWN_LINES: Record<string, MessageKey> = {
  invoices: "rpl.line.invoices",
  store_use: "rpl.line.storeUse",
  lottery_estimate: "rpl.kind.lottery",
  commission_estimate: "rpl.line.commission",
  fuel_card_fees: "rpl.line.fuelCardFees",
};

function lineName(key: string, name: string): string {
  if (key in OWN_LINES) return t(OWN_LINES[key]);
  // A built-in Daily book line, in the person's language.
  if (`sb.${key}` in en) return t(`sb.${key}` as MessageKey);
  return entryKindName(key, name);
}

export default function RetailPL() {
  useT(); // re-render on a language switch
  const [sp, setSP] = useSearchParams();
  const from = sp.get("from") ?? "";
  const to = sp.get("to") ?? "";
  const range: IsoRange = isoDay.test(from) && isoDay.test(to) && from <= to
    ? { from, to } : presetRange("this_month", todayIso());
  const month = wholeMonth(range);

  const problem = rangeProblem(range, MAX_DAYS);
  const canEdit = canDo("monthly.update");

  const pl = useRetailPL(range, !problem);
  const entries = useRetailPLEntries(range, !problem);
  const qc = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState<RetailPLEntry | "new" | null>(null);
  const [deleting, setDeleting] = useState<RetailPLEntry | null>(null);
  const [changing, setChanging] = useState<ChangedFigure | null>(null);
  const [busy, setBusy] = useState(false);

  const pick = (r: IsoRange) => setSP({ from: r.from, to: r.to });
  const step = (by: number) => {
    if (!month) return;
    const next = shiftMonth(month.year, month.month, by);
    pick(monthRange(next.year, next.month));
  };
  const refresh = () => qc.invalidateQueries({ queryKey: ["retail-pl"] });

  async function run(work: () => Promise<void>, done: string, failed: string) {
    setBusy(true);
    try {
      await work();
      toast({ message: done, tone: "success" });
      await refresh();
    } catch (err) {
      toast({ message: apiErrorMessage(err, failed), tone: "error" });
    } finally {
      setBusy(false);
    }
  }
  const count = (slug: string, counted: boolean) => run(
    () => countBankLine(slug, counted),
    counted ? t("rpl.bank.counted") : t("rpl.bank.leftOut"), t("rpl.bank.failed"),
  );

  // A changed figure belongs to a month, so it is changed on one.
  const hands: Hands = {
    busy, canEdit, onChange: month && canEdit ? setChanging : null,
    onLeaveOut: (slug) => { void count(slug, false); },
  };

  const picker = (
    <DateRangePicker
      value={range} onChange={pick} maxDays={MAX_DAYS} aria-label={t("pl.period")}
    />
  );
  // A new amount starts today, or on the last of the days shown.
  const today = todayIso();
  const startDay = today >= range.from && today <= range.to ? today : range.to;

  return (
    <PageShell gap="1rem">
      <PageCrumbs />
      <PageHeader
        title={navWord("Retail P&L")}
        subtitle={rangeLabel(range)}
        actions={(
          <div className={styles.actions}>
            {month ? (
              <PeriodStepper
                unit="month" variant="chevrons"
                onPrev={() => step(-1)} onNext={() => step(1)}
              >
                {picker}
              </PeriodStepper>
            ) : picker}
            <Button
              perm="monthly.update" disabled={!entries.data}
              onClick={() => setEditing("new")}
            >
              {t("rpl.add")}
            </Button>
          </div>
        )}
      />
      {problem && <Alert tone="info">{problem}</Alert>}
      {pl.isLoading && <PageSkeleton header={false} />}
      {pl.isError && (
        <ErrorState
          message={apiErrorMessage(pl.error, t("rpl.loadFailed"))}
          onRetry={() => { void pl.refetch(); }}
        />
      )}
      {pl.data && (
        <>
          <Totals pl={pl.data} />
          <div className={styles.parts}>
            <StorePart pl={pl.data} hands={hands} />
            {pl.data.fuel && <FuelPart fuel={pl.data.fuel} hands={hands} />}
            <LinesPart
              title={t("rpl.expenses")} lines={pl.data.expenses}
              total={pl.data.expenses_cents} totalLabel={t("pl.totalExpenses")}
              empty={t(canEdit ? "rpl.noExpenses" : "rpl.noExpensesYet")} hands={hands}
            />
            {pl.data.other_income.length > 0 && (
              <LinesPart
                title={t("rpl.otherIncome")} lines={pl.data.other_income}
                total={pl.data.other_income_cents} totalLabel={t("rpl.totalOtherIncome")}
                empty="" hands={hands}
              />
            )}
            <ResultPart pl={pl.data} />
          </div>
          {!month && canEdit && <p className="ds-muted">{t("rpl.fig.monthOnly")}</p>}
          <GoodToKnow pl={pl.data} canEdit={canEdit} />
          <NotCounted
            rows={pl.data.left_out} busy={busy}
            onCount={(s) => { void count(s, true); }}
          />
        </>
      )}
      {entries.isError && (
        <ErrorState
          message={apiErrorMessage(entries.error, t("rpl.loadFailed"))}
          onRetry={() => { void entries.refetch(); }}
        />
      )}
      {entries.data && (
        <Typed
          rows={entries.data.rows} canEdit={canEdit}
          onEdit={setEditing} onDelete={setDeleting}
        />
      )}

      {editing != null && entries.data && (
        <RetailPLEntryForm
          row={editing === "new" ? null : editing}
          options={entries.data.options} day={startDay}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); void refresh(); }}
        />
      )}
      {changing != null && month && (
        <RetailPLFigureForm
          key={changing.key} figure={changing}
          month={range.from}
          monthLabel={formatMonthYear(
            Number(range.from.slice(0, 4)), Number(range.from.slice(5, 7)),
          )}
          onClose={() => setChanging(null)}
          onSaved={() => { setChanging(null); void refresh(); }}
        />
      )}
      <ConfirmDelete
        item={deleting}
        title={(e) => t("rpl.entry.deleteTitle", {
          name: entryKindName(e.slug, e.name), amount: cents(e.amount_cents),
        })}
        message={() => t("rpl.entry.deleteBody")}
        run={(e) => deleteRetailPLEntry(e.id)}
        done={() => t("rpl.entry.deleted")}
        failed={t("rpl.entry.deleteFailed")}
        onDone={() => { void refresh(); }}
        onClose={() => setDeleting(null)}
      />
    </PageShell>
  );
}

function Totals({ pl }: { pl: RetailPLData }) {
  const sales = pl.sales_cents + (pl.fuel?.sales_cents ?? 0);
  const share = (n: number) => (sales > 0
    ? t("rpl.ofSales", { pct: Math.round((n / sales) * 1000) / 10 }) : undefined);
  return (
    <KpiGrid minWidth="12rem">
      <KpiCard label={t("rpl.allSales")} value={cents(sales)} />
      <KpiCard
        label={t("rpl.grossProfit")} value={cents(pl.gross_profit_cents)}
        sub={share(pl.gross_profit_cents)}
      />
      <KpiCard label={t("pl.totalExpenses")} value={cents(pl.expenses_cents)} />
      <KpiCard
        label={t("pl.netProfit")} value={cents(pl.net_profit_cents)} colorValue
        tone={pl.net_profit_cents >= 0 ? "positive" : "negative"}
        sub={share(pl.net_profit_cents)}
      />
    </KpiGrid>
  );
}

const SOURCES: Record<RetailPLLine["source"], MessageKey> = {
  book: "pl.source.daily", bank: "pl.source.bank", typed: "rpl.source.typed",
  invoices: "rpl.source.invoices",
  fuel: "rpl.source.fuel", estimate: "rpl.source.estimate",
};

/** What a person may do to a line that filled itself. */
interface Hands {
  busy: boolean;
  canEdit: boolean;
  /** Null unless one whole month shows, to a person who may edit. */
  onChange: ((figure: ChangedFigure) => void) | null;
  onLeaveOut: (slug: string) => void;
}

/** The statement's lines as rows. Every automatic one may be changed,
 *  and a bank one left out (the store may have that money somewhere
 *  else); a typed one is changed under "Typed by hand". */
function rowsOf(
  lines: RetailPLLine[], sign: 1 | -1, { busy, canEdit, onChange, onLeaveOut }: Hands,
): StatementRow[] {
  return lines.map((line) => {
    const name = lineName(line.key, line.name);
    // Leaving out needs bank money: a changed line whose bank rows went
    // elsewhere would vanish with no way back.
    const leavable = line.source === "bank" && line.auto_cents !== 0;
    return {
      key: `${line.source}-${line.key}`, name,
      amount: (sign * line.amount_cents) / 100,
      source: {
        label: t(SOURCES[line.source]), tone: line.source === "typed" ? "neutral" : "info",
      },
      note: line.auto_cents != null
        ? t("rpl.fig.auto", { amount: cents(sign * line.auto_cents) })
        : line.source === "invoices" && line.count > 0
          ? tn("rpl.invoiceCount", line.count, fmtNumber) : undefined,
      action: line.source === "typed" || !canEdit || !(onChange || leavable) ? undefined : (
        <RowActions title={name} actions={[
          {
            label: t("rpl.fig.change"), disabled: busy,
            hidden: onChange == null,
            onClick: () => onChange?.({
              key: line.key, name, amount: line.amount_cents,
              auto: line.auto_cents,
            }),
          },
          {
            label: t("rpl.bank.leaveOut"), disabled: busy,
            hidden: !leavable,
            onClick: () => onLeaveOut(line.key),
          },
        ]} />
      ),
    };
  });
}

function StorePart({ pl, hands }: { pl: RetailPLData; hands: Hands }) {
  const rows = rowsOf(pl.sales, 1, hands);
  if (pl.cost.length > 0) {
    rows.push(
      { key: "sales", name: t("rpl.storeSales"), amount: pl.sales_cents / 100, strong: true },
      ...rowsOf(pl.cost, -1, hands),
      { key: "cost", name: t("rpl.costOfGoods"), amount: -pl.cost_cents / 100, strong: true },
    );
  }
  return (
    <Section title={t("rpl.store")}>
      <Card>
        <StatementTable
          rows={rows} empty={t("rpl.noSales")}
          total={pl.store_profit_cents / 100} totalLabel={t("rpl.storeProfit")}
        />
      </Card>
    </Section>
  );
}

/** Fuel sold with no cost: only the way that is open to this person,
 *  on these dates. A month with a fuel invoice takes no typed bill. */
function noCostNote(fuel: RetailPLFuel, { canEdit, onChange }: Hands): MessageKey {
  if (!canEdit) return "rpl.fuel.noCostYet";
  if (!fuel.has_invoices) return "rpl.fuel.noCostNote";
  return onChange ? "rpl.fuel.noCostInvoice" : "rpl.fuel.noCostInvoiceOnly";
}

function FuelPart({ fuel, hands }: { fuel: RetailPLFuel; hands: Hands }) {
  const rows: StatementRow[] = [{
    key: "sales", name: t("rpl.fuel.sales"), amount: fuel.sales_cents / 100,
    note: fuel.gallons > 0
      ? t("rpl.fuel.gallons", { gallons: fmtQuantity(fuel.gallons) }) : undefined,
  }];
  const changed = fuel.auto_cost_cents != null;
  const add = (
    key: string, amount: number, name: MessageKey, note?: string, always = false,
  ) => {
    if (amount !== 0 || always) rows.push({ key, name: t(name), amount: (amount || 0) / 100, note });
  };
  add(
    "cost", -fuel.cost_cents, "rpl.fuel.cost",
    fuel.auto_cost_cents != null
      ? t("rpl.fig.auto", { amount: cents(-fuel.auto_cost_cents) })
      : t("rpl.fuel.costNote"),
    // Changed to nothing, the line stays: it says what was automatic.
    changed,
  );
  add("bought", -fuel.bought_cents, "rpl.fuel.bought", t("rpl.fuel.boughtNote"));
  add(
    "noCost", -fuel.no_cost_sales_cents, "rpl.fuel.noCost",
    t(noCostNote(fuel, hands)),
  );
  add(
    "overShort", fuel.over_short_cents, "rpl.fuel.overShort",
    t("rpl.fuel.gallons", { gallons: fmtQuantity(fuel.over_short_gallons) }),
  );
  // The fuel's cost is one figure to a person, whichever way it came.
  const { onChange } = hands;
  const whole = fuel.cost_cents + fuel.bought_cents + fuel.no_cost_sales_cents;
  return (
    <Section
      title={t("rpl.fuel")}
      actions={onChange ? (
        <Button
          tone="secondary" size="sm" perm="monthly.update" disabled={hands.busy}
          onClick={() => onChange({
            key: "fuel_cost", name: t("rpl.fig.fuelCost"), amount: whole,
            auto: fuel.auto_cost_cents,
          })}
        >
          {t("rpl.fuel.changeCost")}
        </Button>
      ) : undefined}
    >
      <Card>
        <StatementTable
          rows={rows} empty="" total={fuel.profit_cents / 100}
          totalLabel={t("rpl.fuelProfit")}
        />
        {fuel.grades.length > 0 && (
          <div className={styles.grades}>
            <Disclosure summary={t("rpl.fuel.byGrade")}>
              <Table>
                <thead>
                  <tr>
                    <th style={thStyle}>{t("rpl.fuel.grade")}</th>
                    <th style={thStyleRight}>{t("rpl.fuel.colGallons")}</th>
                    <th style={thStyleRight}>{t("rpl.fuel.colSales")}</th>
                    {!changed && <th style={thStyleRight}>{t("rpl.fuel.colCost")}</th>}
                  </tr>
                </thead>
                <tbody>
                  {fuel.grades.map((g) => (
                    <tr key={g.name}>
                      <td style={tdStyle}>{g.name}</td>
                      <td style={tdStyleRight} className="ds-mono">{fmtQuantity(g.gallons)}</td>
                      <td style={tdStyleRight} className="ds-mono">{cents(g.sales_cents)}</td>
                      {/* A changed cost is one figure: the grades' own
                          no longer add up to it. */}
                      {!changed && (
                        <td style={tdStyleRight} className="ds-mono">
                          {g.cost_cents > 0 ? cents(g.cost_cents) : "—"}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </Table>
            </Disclosure>
          </div>
        )}
      </Card>
    </Section>
  );
}

function LinesPart({ title, lines, total, totalLabel, empty, hands }: {
  title: string; lines: RetailPLLine[]; total: number; totalLabel: string;
  empty: string; hands: Hands;
}) {
  return (
    <Section title={title}>
      <Card>
        <StatementTable
          rows={rowsOf(lines, 1, hands)} empty={empty}
          total={total / 100} totalLabel={totalLabel}
        />
      </Card>
    </Section>
  );
}

/** How the parts make the net profit. A part with nothing disappears. */
function ResultPart({ pl }: { pl: RetailPLData }) {
  const part = (key: string, name: MessageKey, amount: number): StatementRow[] => (
    amount !== 0 ? [{ key, name: t(name), amount: amount / 100 }] : []
  );
  return (
    <Section title={t("rpl.result")}>
      <Card>
        <StatementTable
          empty="" total={pl.net_profit_cents / 100} totalLabel={t("pl.netProfit")}
          rows={[
            { key: "store", name: t("rpl.storeProfit"), amount: pl.store_profit_cents / 100 },
            ...(pl.fuel ? [{
              key: "fuel", name: t("rpl.fuelProfit"), amount: pl.fuel_profit_cents / 100,
            }] : []),
            ...part("income", "rpl.otherIncome", pl.other_income_cents),
            {
              key: "gross", name: t("rpl.grossProfit"),
              amount: pl.gross_profit_cents / 100, strong: true,
            },
            ...part("expenses", "rpl.expenses", -pl.expenses_cents),
            ...part("cash", "rpl.cashOverShort", pl.cash_over_short_cents),
          ]}
        />
      </Card>
    </Section>
  );
}

/** What may change the figures, each in one sentence. Nothing here is
 *  a job the store must do. */
function GoodToKnow({ pl, canEdit }: { pl: RetailPLData; canEdit: boolean }) {
  // Vendor invoices are a module of their own: name it only where it is.
  const features = useSessionStatus().data?.features;
  const purchases = canAccess("/purchase-invoices")
    && !!features?.includes("module_price_book");
  const c = pl.checks;
  const notes: { key: string; body: ReactNode }[] = [];
  const say = (key: string, show: boolean, body: () => ReactNode) => {
    if (show) notes.push({ key, body: body() });
  };
  say("goods", c.no_goods_cost, () => t(
    !canEdit ? "rpl.know.noGoodsCostYet"
      : purchases
        ? "rpl.know.noGoodsCostInvoices" : "rpl.know.noGoodsCost",
  ));
  say("register", c.register_days_not_in_book.length > 0, () => (
    <>
      {tn("rpl.know.registerDays", c.register_days_not_in_book.length, fmtNumber)}
      <DayLinks days={c.register_days_not_in_book} to="/store-book/day" />
    </>
  ));
  const estimated = (key: string) => canEdit && pl.other_income.some(
    (l) => l.key === key && l.auto_cents == null,
  );
  say("estimate", estimated("lottery_estimate"), () => t("rpl.know.estimate"));
  say("estimateOther", estimated("commission_estimate"), () => t("rpl.know.estimateOther"));
  say("cash", !pl.cash_counted && pl.days_in_book > 0, () => t("rpl.know.cashNotCounted"));
  say("closed", c.days_not_closed.length > 0, () => (
    <>
      {tn("rpl.know.daysNotClosed", c.days_not_closed.length, fmtNumber)}
      <DayLinks days={c.days_not_closed} to="/store-book/day" />
    </>
  ));
  say("cashDays", c.cash_days_differ.length > 0, () => (
    <>
      {tn("rpl.know.cashDiffers", c.cash_days_differ.length, fmtNumber)}
      <DayLinks days={c.cash_days_differ.map((d) => d.day)} to="/store-book/day" />
    </>
  ));
  say("fuelDays", c.fuel_days_differ.length > 0, () => (
    <>
      {tn("rpl.know.fuelDiffers", c.fuel_days_differ.length, fmtNumber)}
      <DayLinks days={c.fuel_days_differ.map((d) => d.day)} to="/store-book/day" />
    </>
  ));
  say("empty", c.fuel_below_empty.length > 0, () => t("rpl.know.fuelBelowEmpty", {
    grades: c.fuel_below_empty.join(", "),
  }));
  for (const d of c.fuel_big_sticks) {
    say(`stick-${d.day}-${d.name}`, true, () => t("rpl.know.bigStick", {
      grade: d.name, day: formatDate(d.day), gallons: fmtQuantity(d.gallons),
    }));
  }
  for (const d of c.fuel_sold_missing) {
    say(`sold-${d.day}-${d.name}`, true, () => t("rpl.know.fuelSoldMissing", {
      grade: d.name, day: formatDate(d.day),
    }));
  }
  say("notSetUp", c.fuel_not_set_up.length > 0, () => (
    <>
      {t("rpl.know.fuelNotSetUp", { grades: c.fuel_not_set_up.join(", ") })}{" "}
      <AppLink to="/fuel/grades" fallback="text">{t("fuel.unsetLink")}</AppLink>
    </>
  ));
  // A field of the store's own is counted by its tick on the Custom
  // fields tab; anything else by where its department goes.
  const passOwn = canDo("custom_fields.update")
    && c.pass_through_in_sales.every((l) => l.key.startsWith("line:"));
  say("pass", c.pass_through_in_sales.length > 0, () => (
    <>
      {t("rpl.know.passThrough", {
        lines: c.pass_through_in_sales.map((l) => lineName(l.key, l.name)).join(", "),
      })}{" "}
      <AppLink
        to={`/account/chart-of-accounts${passOwn ? "?tab=fields" : ""}`} fallback="text"
      >
        {navWord("Chart of accounts")}
      </AppLink>
    </>
  ));
  say("bank", c.bank_rows_without_category > 0, () => (
    <>
      {tn("rpl.know.bankRows", c.bank_rows_without_category, fmtNumber)}{" "}
      <AppLink to="/bank-transactions" fallback="text">{navWord("Reconcile")}</AppLink>
    </>
  ));
  say("monthly", c.bank_on_monthly, () => (
    <>
      {t("rpl.know.bankOnMonthly")}{" "}
      <AppLink to="/monthly" fallback="text">{navWord("Monthly P&L")}</AppLink>
    </>
  ));
  if (notes.length === 0) return null;
  return (
    <Section title={t("rpl.goodToKnow")}>
      <Card>
        <ul className={styles.list}>
          {notes.map((n) => <li key={n.key}>{n.body}</li>)}
        </ul>
      </Card>
    </Section>
  );
}

const REASONS: Record<RetailPLLeftOut["reason"], MessageKey> = {
  derived: "rpl.why.derived",
  subtotal: "rpl.why.subtotal", carried: "rpl.why.carried",
  fuel_invoices: "rpl.why.fuelInvoices",
  lottery_line: "rpl.why.lotteryLine", typed: "rpl.why.typed",
  choice: "rpl.why.choice", paid_from_register: "rpl.why.paidFromRegister",
  to_verify: "rpl.why.toVerify",
  changed: "rpl.why.changed", real_commission: "rpl.why.realCommission",
};

function NotCounted({ rows, busy, onCount }: {
  rows: RetailPLLeftOut[]; busy: boolean; onCount: (slug: string) => void;
}) {
  if (rows.length === 0) return null;
  return (
    <Section title={t("rpl.notCounted")}>
      <Card>
        <ul className={styles.list}>
          {rows.map((x) => {
            const name = lineName(x.key, x.name);
            return (
              <li key={`${x.key}-${x.reason}`} className={styles.leftOut}>
                <span>
                  {name}
                  <span className={styles.why}>{t(REASONS[x.reason])}</span>
                </span>
                <span className="ds-mono">{cents(x.amount_cents)}</span>
                {x.bank && (
                  <Button
                    tone="secondary" size="sm" perm="monthly.update" disabled={busy}
                    aria-label={t("rpl.bank.countNamed", { name })}
                    onClick={() => onCount(x.key)}
                  >
                    {t("rpl.bank.count")}
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      </Card>
    </Section>
  );
}

// Deleting a typed amount is its own box, off for a store until the
// platform turns it on.
const DELETE_PERM = "retail_pl.delete";

function Typed({ rows, canEdit, onEdit, onDelete }: {
  rows: RetailPLEntry[];
  canEdit: boolean;
  onEdit: (row: RetailPLEntry) => void;
  onDelete: (row: RetailPLEntry) => void;
}) {
  const hasActions = canEdit || canDo(DELETE_PERM);
  return (
    <Section title={t("rpl.typedByHand")}>
      <Card>
        {rows.length === 0 ? (
          <Empty>{t(canEdit ? "rpl.nothingTyped" : "rpl.nothingTypedYet")}</Empty>
        ) : (
          <Table>
            <thead>
              <tr>
                <th style={thStyle}>{t("rpl.entry.date")}</th>
                <th style={thStyle}>{t("rpl.hand.colFor")}</th>
                <th style={thStyle}>{t("rpl.hand.colNote")}</th>
                <th style={thStyleRight}>{t("rpl.entry.amount")}</th>
                {hasActions && <th style={thStyleRight} aria-label={t("common.actions")} />}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td style={tdStyle} className="ds-mono">{formatDate(row.day)}</td>
                  <td style={tdStyle}>{entryKindName(row.slug, row.name)}</td>
                  <td style={tdStyle}>{row.note}</td>
                  <td style={tdStyleRight} className="ds-mono">{cents(row.amount_cents)}</td>
                  {hasActions && (
                    <td style={tdStyleRight}>
                      <RowActions actions={[
                        {
                          label: t("common.edit"), onClick: () => onEdit(row),
                          perm: "monthly.update",
                        },
                        {
                          label: t("common.delete"), onClick: () => onDelete(row),
                          tone: "danger", perm: DELETE_PERM,
                        },
                      ]} />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </Section>
  );
}
