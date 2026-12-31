import { useEffect } from "react";
import { useLocation } from "react-router-dom";

import { getCurrentIdentity } from "../lib/auth";
import { leftAt, nameHere, usePlaces } from "../lib/places";
import { Breadcrumbs } from "./ui";
import {
  CHECK_HOME, filterNavForRole, navTrail, workspaceForPath, type NavCrumb,
} from "./navConfig";
import type { NavGroup } from "./SlimSidebar";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";

/** The trail above every page title (UI-STANDARDS §7b). The first
 *  crumbs come from the sidebar (`NAV`), never typed by hand, so a
 *  page carries ONE name: its sidebar label is its trail crumb and
 *  its title.
 *
 *  - A sidebar page: `<PageCrumbs />` → "Money services / Transfers".
 *  - A page under one: `<PageCrumbs current={`Transfer #${id}`} />`
 *    → "Money services / Transfers / Transfer #12" (the sidebar
 *    item whose route prefixes this URL becomes a link).
 *  - A page the sidebar does not list: name the sidebar page it
 *    hangs off with `under`, and any pages in between with `via`:
 *    `<PageCrumbs under="/transfers" via={[{ label: "Transfer #12",
 *    to: "/transfers/12" }]} current="Edit" />`.
 *
 *  Before the trail, "← Back to …" returns to the page the person came
 *  from, as they left it; the trail's links do the same
 *  (lib/places.ts, UI-STANDARDS §7b "Going back"). A page opened from
 *  the sidebar has none; one opened by its address goes to the page
 *  it hangs off. */
export function PageCrumbs({
  current, under, via = [], back = true, tab = false,
}: {
  current?: string;
  under?: string;
  via?: NavCrumb[];
  /** False on a day book, whose header has its own way back to the
   *  calendar. */
  back?: boolean;
  /** The page is a tab of the one above it: that page is one press
   *  away already, so Back shows only for a page the person came from. */
  tab?: boolean;
}) {
  const t = useT(); // re-render when the language changes
  const { pathname } = useLocation();
  const identity = getCurrentIdentity();
  // Module flags only hide items; they never change which item a
  // URL sits under, so the trail does not wait on session-status.
  const path = under ?? pathname;
  // A check cashing page sits under that app's sidebar, and its
  // trail starts with the app's name: "Check cashing / Customers".
  const checks = workspaceForPath(path) === "checks";
  const groups = filterNavForRole(
    identity?.role ?? "",
    identity?.permissions ?? [],
    undefined,
    checks ? "checks" : "backoffice",
    // Like module flags, impersonation only hides a group; it never
    // changes which group a URL sits under (Developer's pages are
    // reachable only while impersonating anyway).
    true,
  );
  // Sidebar crumbs read in the person's language like the sidebar
  // itself; `via` and `current` arrive already translated.
  const crumbs = [
    ...(checks ? [{ label: navWord("Check cashing"), to: CHECK_HOME }] : []),
    ...navTrail(path, groups)
      .map((c) => ({ ...c, label: navWord(c.label) })),
    ...via,
  ];
  const parent = current ? crumbs.at(-1) : undefined;
  if (current) crumbs.push({ label: current });
  const name = crumbs.at(-1)?.label ?? "";
  useEffect(() => { nameHere(pathname, name); }, [pathname, name]);

  const places = usePlaces();
  const before = places.at(-1)?.path === pathname ? places.at(-2) : undefined;
  const from = before
    ? { label: before.label || pageName(before.path, groups), to: before.path + before.search }
    : parent?.to && !tab ? { label: parent.label, to: parent.to } : undefined;
  return (
    <Breadcrumbs
      crumbs={crumbs.map((c) => (c.to ? { ...c, to: leftAt(c.to, places) } : c))}
      back={back && from ? {
        to: from.to,
        label: from.label ? t("common.backTo", { page: from.label }) : t("common.back"),
      } : undefined}
    />
  );
}

/** A sidebar page's name ("Dashboard" draws no trail of its own). */
function pageName(path: string, groups: NavGroup[]): string {
  const own = navTrail(path, groups).at(-1);
  return own?.to?.split("?")[0] === path ? navWord(own.label) : "";
}
