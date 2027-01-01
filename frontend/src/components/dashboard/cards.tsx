import type { ReactNode } from "react";

import type { DashboardCardKey, DashboardSummary } from "../../api/dashboard";
import type { MessageKey } from "../../i18n";
import { RecentReceipts, RegisterActivityTiles } from "../RegisterActivity";
import {
  BankCard, ClockedInCard, DepartmentsCard, HourlySalesCard, PurchasesCard, RecentBatchesCard,
  RecentTransfersCard, StoreSalesCard, TodayTransfersCard,
} from "./MoreCards";
import {
  CompaniesCard, ProfitCard, SalesCard, TodoCard, TransfersCard, type Period,
} from "./StandardCards";
import { isEmptyMonth, todoOf } from "./figures";

export interface Card {
  key: DashboardCardKey;
  label: MessageKey;
  size: "wide" | "narrow" | "small" | "full";
  /** On the Dashboard of someone who changed nothing. */
  standard: boolean;
  /** On this person's Dashboard. */
  on: boolean;
  draw: () => ReactNode;
}

/** Every card this person may have, in the one order of the page: the
 *  ones the server sent something for. A card is never offered, in
 *  Customize either, to someone who lacks its box. */
export function cardsOf(d: DashboardSummary, transfers: {
  period: Period; setPeriod: (next: Period) => void;
}): Card[] {
  const cards: Omit<Card, "on">[] = [];
  // Draws nothing for a null: it did not arrive, so it is not theirs.
  function card<T>(
    key: DashboardCardKey, label: MessageKey, size: Card["size"], standard: boolean,
    block: T | null | undefined, draw: (block: T) => ReactNode,
  ) {
    if (block != null) cards.push({ key, label, size, standard, draw: () => draw(block) });
  }
  const { period, setPeriod } = transfers;
  const todo = todoOf(d);
  const hasSales = d.sales !== null
    && (d.sales.month_to_date > 0 || d.sales.trend.some((p) => p.amount > 0));
  const retailEmpty = d.retail_pl_month !== null && isEmptyMonth(d.retail_pl_month);
  // The store's numbers make a full page out of a few cards, and the
  // rest wait in Customize. Without them (a cashier, or someone who
  // holds one box) the few cards they have all stay.
  const few = d.view !== "overview"
    || !(d.transfer_days || hasSales || d.pl_month || d.retail_pl_month);

  card("transfers", "dash.transfers", "wide", true, d.transfer_days, (days) => (
    <TransfersCard days={days} today={d.today} period={period} onPeriod={setPeriod} />
  ));
  card("companies", "dash.byCompany", "narrow", true, d.transfer_days, (days) => (
    <CompaniesCard
      days={days} today={d.today} period={period}
      companies={(d.company_stats ?? []).map((c) => c.company)}
    />
  ));
  card("sales", "dash.sales", "wide", hasSales || few, d.sales, (sales) => <SalesCard sales={sales} />);
  card("store_sales", "dash.storeSales", "small", true, d.store_sales, (s) => <StoreSalesCard {...s} />);
  card("todo", "dash.todo", "narrow", true, todo.length > 0 ? d : null, () => <TodoCard d={d} />);
  card("profit", "dash.monthlyPl", "wide", true, d.pl_month, (pl) => <ProfitCard pl={pl} />);
  // An MSB that sells nothing in Retail is not shown an empty one.
  card("retail_profit", "dash.retailPl", "wide", !(retailEmpty && d.pl_month), d.retail_pl_month,
    (pl) => <ProfitCard pl={pl} retail />);
  card("purchases", "dash.purchases", "small", few, d.purchases, (p) => <PurchasesCard purchases={p} />);
  card("clocked_in", "dash.clockedInNow", "small", few, d.clocked_in, (people) => <ClockedInCard people={people} />);
  card("bank", "dash.bankAccounts", "narrow", few, d.stripe_accounts, (a) => <BankCard accounts={a} />);
  card("register", "dash.register", "full", few, d.register, (r) => <RegisterActivityTiles register={r} />);
  card("hourly_sales", "dash.hourlySales", "full", few, d.sales?.hourly, (h) => <HourlySalesCard hourly={h} />);
  card("departments", "dash.departments", "full", few, d.top_departments, (top) => <DepartmentsCard top={top} />);
  card("receipts", "register.latestReceipts", "full", few,
    d.recent_receipts?.length ? d.recent_receipts : null, (r) => <RecentReceipts receipts={r} />);
  card("recent_transfers", "dash.recentTransfers", "wide", few, d.recent_transfers,
    (rows) => <RecentTransfersCard rows={rows} />);
  card("recent_batches", "dash.recentBatches", "wide", few, d.recent_batches,
    (rows) => <RecentBatchesCard rows={rows} />);
  card("today_transfers", "dash.todayTransfers", "full", few, d.today_transfers,
    (rows) => <TodayTransfersCard rows={rows} totals={d.totals} />);

  const { show, hide } = d.cards;
  return cards.map((c) => ({
    ...c, on: !hide.includes(c.key) && (c.standard || show.includes(c.key)),
  }));
}
