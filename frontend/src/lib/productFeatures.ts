import type { MessageKey } from "../i18n";

// What DineroBook does, by the part of the business it serves: the
// ONE copy of the product tour (components/SiteSections.tsx renders
// it on /features).
//
// Every line is something the product does today. No invented
// customers, stats or quotes. A module a store gets only when the
// platform switches it on (an opt-in flag) carries `onRequest`, and
// the page says so.

export interface ProductModule {
  name: MessageKey;
  body: MessageKey;
  onRequest?: boolean;
}

export interface ProductGroup {
  key: "store" | "counter" | "office";
  title: MessageKey;
  lead: MessageKey;
  modules: ProductModule[];
}

export const PRODUCT_GROUPS: ProductGroup[] = [
  {
    key: "store",
    title: "site.store.title",
    lead: "site.store.lead",
    modules: [
      { name: "site.store.book", body: "site.store.bookBody" },
      { name: "site.store.tickets", body: "site.store.ticketsBody" },
      { name: "site.store.fuel", body: "site.store.fuelBody", onRequest: true },
      { name: "site.store.lottery", body: "site.store.lotteryBody" },
      { name: "site.store.price", body: "site.store.priceBody" },
    ],
  },
  {
    key: "counter",
    title: "site.counter.title",
    lead: "site.counter.lead",
    modules: [
      { name: "site.counter.transfers", body: "site.counter.transfersBody" },
      { name: "site.counter.book", body: "site.counter.bookBody" },
      { name: "site.counter.checks", body: "site.counter.checksBody", onRequest: true },
      { name: "site.counter.returned", body: "site.counter.returnedBody" },
      { name: "site.counter.ach", body: "site.counter.achBody" },
    ],
  },
  {
    key: "office",
    title: "site.office.title",
    lead: "site.office.lead",
    modules: [
      { name: "site.office.bank", body: "site.office.bankBody" },
      { name: "site.office.pl", body: "site.office.plBody" },
      { name: "site.office.stores", body: "site.office.storesBody" },
      { name: "site.office.team", body: "site.office.teamBody" },
      { name: "site.office.reports", body: "site.office.reportsBody" },
    ],
  },
];
