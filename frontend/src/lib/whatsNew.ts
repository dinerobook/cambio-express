import type { MessageKey } from "../i18n";
import type { ProfileResponse } from "../api/account";
import { canAccessWith, hasPermissionWith, isStorePageForPlatform, PLATFORM_ROLES } from "./access";
import type { IdentityClaims } from "./auth";
import { MONEY_SERVICES_MODULE } from "./storeModules";

// The "What's new" list (UI-STANDARDS §12), opened from the person's
// menu in the top bar. Every release that changes something a store
// notices adds ONE entry at the TOP, in the same PR:
//
//   1. `n`: one more than the entry below it. A person's own login keeps
//      the highest number they have read, so a number is never reused
//      or changed.
//   2. `date`: the day it goes live.
//   3. `whatsNew.<name>` and `whatsNew.<name>Body` in i18n/en.ts AND
//      es.ts: what the person can do now and where, one or two
//      sentences, in the words of the screen. No fixes nobody saw.
//   4. Who it is for: `module` (the store's switch), and `to` (its page)
//      or `perm` (a box). Nobody reads about what they cannot open.
//
// Keep the newest 20: an older one is deleted with its words.

const RETAIL_PRICE_BOOK = "module_price_book";
/** Check cashing, the one module the Check Desk Windows app shows. */
export const CHECK_DESK = "check_desk";

export interface WhatsNewEntry {
  n: number;
  /** ISO day. */
  date: string;
  title: MessageKey;
  body: MessageKey;
  /** The store module or switch it belongs to; none = every store. */
  module?: string;
  /** Its page: the link, and only people who may open it are told. */
  to?: string;
  /** "resource.action", when the page opens for more people than the
   *  change is for. */
  perm?: string;
}

export const WHATS_NEW: readonly WhatsNewEntry[] = [
  {
    n: 9, date: "2027-01-02", module: CHECK_DESK, to: "/check-cashing/settings",
    title: "whatsNew.ofac", body: "whatsNew.ofacBody",
  },
  {
    n: 8, date: "2027-01-01", to: "/dashboard",
    title: "whatsNew.dashboard", body: "whatsNew.dashboardBody",
  },
  {
    n: 7, date: "2027-01-01", module: CHECK_DESK, to: "/check-cashing",
    title: "whatsNew.cashCheck", body: "whatsNew.cashCheckBody",
  },
  {
    n: 6, date: "2026-12-31",
    title: "whatsNew.filters", body: "whatsNew.filtersBody",
  },
  {
    n: 5, date: "2026-12-31", module: CHECK_DESK, to: "/check-cashing/checks",
    perm: "check_cashing_checks.update",
    title: "whatsNew.fixCheck", body: "whatsNew.fixCheckBody",
  },
  {
    n: 4, date: "2026-12-31", module: MONEY_SERVICES_MODULE, to: "/batches",
    perm: "batches.update",
    title: "whatsNew.latePull", body: "whatsNew.latePullBody",
  },
  {
    n: 3, date: "2026-12-28", module: RETAIL_PRICE_BOOK, to: "/purchase-invoices",
    title: "whatsNew.purchases", body: "whatsNew.purchasesBody",
  },
  {
    n: 2, date: "2026-12-24", module: MONEY_SERVICES_MODULE, to: "/monthly",
    title: "whatsNew.tally", body: "whatsNew.tallyBody",
  },
  {
    n: 1, date: "2026-12-23", module: CHECK_DESK, to: "/check-cashing/settings/devices",
    perm: "check_cashing_manage.update",
    title: "whatsNew.windows", body: "whatsNew.windowsBody",
  },
];

/** What a person has read once they open the list today: every entry,
 *  the ones not meant for them too, so a box given later does not bring
 *  back old news. */
export const NEWEST = WHATS_NEW[0].n;

export interface Reader {
  identity: IdentityClaims | null;
  /** The store's modules; undefined while they are not known yet. */
  features: readonly string[] | undefined;
  /** Inside the Check Desk Windows app: check cashing and nothing else. */
  deskApp?: boolean;
}

/** A platform login with no store reads every entry (they answer the
 *  stores' questions), without the links: there is no store to open. */
function readsAll(identity: IdentityClaims): boolean {
  return PLATFORM_ROLES.includes(identity.role) && identity.store_id == null;
}

/** The entries this person may use, newest first. */
export function entriesFor(
  { identity, features, deskApp = false }: Reader,
  all: readonly WhatsNewEntry[] = WHATS_NEW,
): WhatsNewEntry[] {
  if (!identity || !features) return [];
  if (readsAll(identity)) return [...all];
  return all.filter((e) => {
    if (deskApp && e.module !== CHECK_DESK) return false;
    if (e.module && !features.includes(e.module)) return false;
    if (e.to && !canAccessWith(identity, e.to)) return false;
    if (e.perm) {
      const [resource, action] = e.perm.split(".", 2);
      return hasPermissionWith(identity, resource, action);
    }
    return true;
  });
}

/** The page an entry links to, or none when there is no store to open. */
export function linkOf(
  entry: WhatsNewEntry, identity: IdentityClaims | null,
): string | undefined {
  return entry.to && !isStorePageForPlatform(identity, entry.to) ? entry.to : undefined;
}

/** Not read yet, and not older than the login itself: to somebody who
 *  joined today nothing from last month is new. */
export function isNew(
  entry: WhatsNewEntry,
  profile: Pick<ProfileResponse, "whats_new_seen" | "created_at">,
): boolean {
  return entry.n > profile.whats_new_seen
    && entry.date >= (profile.created_at || "").slice(0, 10);
}
