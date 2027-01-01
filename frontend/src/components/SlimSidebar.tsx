import { useEffect, useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";

import { CountBadge, leaves } from "./ui";
import { sectionSlug } from "./navConfig";
import { canAccess } from "../lib/access";
import { START_HERE } from "../lib/places";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";
import { inDesktopApp } from "../lib/scanner";
import styles from "./SlimSidebar.module.css";

export interface NavItem {
  to: string;
  label: string;
  icon: ReactNode;
  /** Roles that should see this item. Omit for "everyone authed". */
  roles?: string[];
  /** Module flag that must be ON for this store (business-type
   *  bundles — e.g. "module_money_services"). Hidden when off. */
  flag?: string;
  /** Shown with `flag` off too, to someone who holds one of `perms`
   *  where this other module is on: a page one of whose tabs needs no
   *  `flag`. */
  orWith?: { flag: string; perms: string[] };
  /** One-line description shown under the label on the section-hub
   *  tile grid. Optional — tiles without one render label-only. */
  desc?: string;
  /** Other tabs of the same page, in order. Someone who may not open
   *  `to` but may open one of these gets the item pointing there
   *  (a staff role with Staff roles but not Staff), so a tab never
   *  becomes unreachable. */
  alt?: string[];
  /** Other pages that belong to this item: the trail names it on
   *  them and the sidebar marks it open there (its page's other
   *  tabs, e.g. Store settings → Billing). */
  also?: string[];
  /** Hidden from someone who holds this permission: they reach the
   *  page another way (ACH batches is a tab of Reconcile). */
  hiddenWith?: string;
}

export interface NavGroup {
  /** Short label that fits under the icon (~10 chars). */
  title: string;
  /** Icon shown in the slim column AND tinted in the fly-out header. */
  icon: ReactNode;
  items: NavItem[];
  /** Roles that should see this group. Omit for "everyone authed". */
  roles?: string[];
  /** When set, the group is a DIRECT LINK: the icon-column button
   *  becomes a NavLink to this path and there is no fly-out / hub.
   *  Use for a section that IS a single destination (the Dashboard)
   *  rather than a menu of sub-pages. `items`
   *  should be `[]` for a direct-link group. */
  to?: string;
  /** Direct-link group only: highlight it on exactly `to`, not on
   *  every page under it (a home link above its own sub-pages). */
  end?: boolean;
  /** Shown only while a superadmin is signed in AS this person
   *  (`session-status.impersonation`) — the Developer tab. The
   *  server refuses its routes to everyone else. */
  impersonation?: boolean;
  /** Direct-link group only: module flag that must be ON for this
   *  store, like `NavItem.flag`. */
  flag?: string;
  /** Hidden from someone who holds this permission: they reach the
   *  page another way (check cashing's Devices is a tab of its
   *  Settings). A box, never a role's name. */
  hiddenWith?: string;
}


/** The app's mark over the sidebar: the Check Desk Windows app has its
 *  own (UI-STANDARDS §8). */
function BrandMark() {
  return inDesktopApp()
    ? <img src="/static/check-desk-logo.svg" alt="" className={styles.deskMark} />
    : <span className={styles.brandMark}>$</span>;
}

/** Slim icon-only sidebar + click-to-open fly-out panel.
 *
 *  Desktop layout: 4.75rem column on the left with one button per
 *  group. Click → fly-out panel slides in showing that group's
 *  items as colored tiles. The panel closes on click-outside,
 *  ESC, or when the route changes (so picking a tile auto-closes).
 *
 *  Mobile (<768px): the AppShell hamburger opens a drawer that
 *  renders the same nav data as a single scrollable column with
 *  the groups stacked. No fly-out, no cramped icons.
 *
 *  ``drawerOpen`` is the mobile-drawer flag from AppShell — passed
 *  through so the component owns its own ``app-sidebar`` class
 *  (the drawer slide animation lives in the legacy styles.css
 *  rules for backwards compat with the existing transitions). */
export function SlimSidebar({
  groups, drawerOpen, brandName = "DineroBook", supportLink,
  supportBadge = 0, drawerHeader,
}: {
  groups: NavGroup[];
  drawerOpen: boolean;
  /** Shown under the brand in the phone drawer (the "Back office |
   *  Check cashing" switch, which the phone top bar has no room
   *  for). */
  drawerHeader?: ReactNode;
  brandName?: string;
  supportLink?: NavItem;
  /** Unread count rendered as a phone-style badge circle on the
   *  support button. 0 hides the badge. */
  supportBadge?: number;
}) {
  const location = useLocation();
  // An item is open on its own page and on the pages it lists in `also`.
  const onAlso = (item: NavItem) => (item.also ?? []).some(
    (p) => location.pathname === p || location.pathname.startsWith(`${p}/`),
  );
  // Labels show through navWord(); NAV itself stays English (it
  // names URLs and the page titles). useT re-renders on a switch.
  const t = useT();
  const [openGroup, setOpenGroup] = useState<string | null>(null);

  // Auto-close the fly-out on route change — picking a tile
  // should land you on the new page with a clean chrome.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- close fly-out when the router navigates; pathname comes from outside React state
    setOpenGroup(null);
  }, [location.pathname]);

  // ESC closes the fly-out (matches the modal pattern across the SPA).
  useEffect(() => {
    if (openGroup === null) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpenGroup(null);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [openGroup]);

  const activeGroup = openGroup
    ? groups.find((g) => g.title === openGroup) ?? null
    : null;

  // Exactly one rail item is highlighted at a time: while a fly-out
  // is open, only its group is; otherwise the item that owns the
  // current route (direct links via NavLink's own match).
  const railClass = (base: string, routeActive: boolean, title?: string) => {
    const on = openGroup !== null ? openGroup === title : routeActive;
    return `${base}${on ? " " + styles.isActive : ""}`;
  };

  return (
    <aside
      className={`app-sidebar${drawerOpen ? " is-open" : ""}`}
      aria-label={t("shell.primaryNavigation")}
    >
      {/* Slim icon column — desktop only (CSS hides on mobile).
          Brand is a single ``$`` tile; the wordmark would overflow
          the 4.75rem column and the tile is recognizable on its
          own.  See ``DrawerBrand`` below for the mobile drawer
          where there's room for the full wordmark. */}
      <div className={styles.iconCol}>
        <div
          className={styles.brand}
          title={brandName}
          aria-label={brandName}
        >
          <BrandMark />
        </div>
        {groups.map((group) => {
          // Direct-link group (e.g. Reports → Report Center): render a
          // NavLink straight to its destination, no fly-out.
          if (group.to) {
            return (
              <NavLink
                state={START_HERE}
                key={group.title}
                to={group.to}
                end={group.end}
                className={({ isActive }) =>
                  railClass(styles.groupBtn, isActive, group.title)}
                title={navWord(group.title)}
                aria-label={navWord(group.title)}
              >
                <span className={styles.groupIcon}>{group.icon}</span>
                <span className={styles.groupLabel}>{navWord(group.title)}</span>
              </NavLink>
            );
          }
          const onRoute = group.items.some(
            (i) => location.pathname.startsWith(i.to),
          );
          return (
            <button
              key={group.title}
              type="button"
              className={railClass(styles.groupBtn, onRoute, group.title)}
              onClick={() => setOpenGroup(
                openGroup === group.title ? null : group.title,
              )}
              aria-expanded={openGroup === group.title}
              aria-haspopup="menu"
              aria-controls={`group-flyout-${group.title.toLowerCase()}`}
              aria-label={t("shell.groupMenu", { group: navWord(group.title) })}
            >
              <span className={styles.groupIcon}>{group.icon}</span>
              <span className={styles.groupLabel}>{navWord(group.title)}</span>
            </button>
          );
        })}
        {supportLink && (
          <NavLink
            state={START_HERE}
            to={supportLink.to}
            className={({ isActive }) => railClass(styles.supportBtn, isActive)}
            title={navWord(supportLink.label)}
            aria-label={
              supportBadge > 0
                ? t("shell.unread", { label: navWord(supportLink.label), count: supportBadge })
                : navWord(supportLink.label)
            }
          >
            <span className={styles.groupIcon}>{supportLink.icon}</span>
            <span className={styles.groupLabel}>{navWord(supportLink.label)}</span>
            <CountBadge count={supportBadge} />
          </NavLink>
        )}
      </div>

      {/* Fly-out panel — desktop only.  Backdrop is a plain
          div + onClick (not a <button>) so it doesn't grab a
          tab stop or announce itself to screen readers — it's
          purely a click-catcher behind the modal panel.  ESC
          closes the panel via the keydown listener above. */}
      {activeGroup && (
        <>
          <div
            className={styles.flyoutBackdrop}
            onClick={() => setOpenGroup(null)}
            aria-hidden="true"
          />
          <div
            id={`group-flyout-${activeGroup.title.toLowerCase()}`}
            ref={leaves}
            className={`${styles.flyoutPanel} ds-rise`}
            role="menu"
          >
            {/* Header doubles as a link into the section's tile
                hub — the fast list stays below for repeat nav, the
                header opens the polished "pick where to go" grid.
                Only for someone who may open the hub (the accountant
                may not): otherwise it is the plain heading. */}
            {canAccess(`/hub/${sectionSlug(activeGroup.title)}`) ? (
            <NavLink
              state={START_HERE}
              to={`/hub/${sectionSlug(activeGroup.title)}`}
              className={styles.flyoutHeader}
              role="menuitem"
              title={t("shell.openHub", { group: navWord(activeGroup.title) })}
            >
              <span className={styles.flyoutHeaderIcon}>
                {activeGroup.icon}
              </span>
              <span className={styles.flyoutHeaderTitle}>
                {navWord(activeGroup.title)}
              </span>
              <span className={styles.flyoutHeaderChevron} aria-hidden="true">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
                  stroke="currentColor" strokeWidth="2" strokeLinecap="round"
                  strokeLinejoin="round">
                  <rect x="3" y="3" width="7" height="7" rx="1.5" />
                  <rect x="14" y="3" width="7" height="7" rx="1.5" />
                  <rect x="3" y="14" width="7" height="7" rx="1.5" />
                  <rect x="14" y="14" width="7" height="7" rx="1.5" />
                </svg>
              </span>
            </NavLink>
            ) : (
              <div className={styles.flyoutHeader}>
                <span className={styles.flyoutHeaderIcon}>{activeGroup.icon}</span>
                <span className={styles.flyoutHeaderTitle}>{navWord(activeGroup.title)}</span>
              </div>
            )}
            <div className={styles.itemList}>
              {activeGroup.items.map((item) => (
                <NavLink
                  state={START_HERE}
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) =>
                    `${styles.itemRow}${isActive || onAlso(item) ? " " + styles.isActive : ""}`
                  }
                  end={false}
                  role="menuitem"
                >
                  <span className={styles.itemIcon}>{item.icon}</span>
                  <span>{navWord(item.label)}</span>
                </NavLink>
              ))}
            </div>
          </div>
        </>
      )}

      {/* Mobile drawer — the AppShell hamburger flips
          ``.app-sidebar`` ``.is-open``; CSS hides the icon column +
          fly-out and shows this drawer block instead. */}
      <div className={styles.drawer}>
        <div className={styles.drawerBrand}>
          <BrandMark />
          <span className={styles.drawerBrandName}>{brandName}</span>
        </div>
        {drawerHeader}
        {groups.map((group) => (
          <div key={group.title} className={styles.drawerGroup}>
            {/* Direct-link group: the title IS the destination, no
                /hub landing and no sub-item list. A section title is a
                link to its hub only for someone who may open it. */}
            {!group.to && !canAccess(`/hub/${sectionSlug(group.title)}`) ? (
              <span className={styles.drawerGroupTitle}>{navWord(group.title)}</span>
            ) : (
            <NavLink
              state={START_HERE}
              to={group.to ?? `/hub/${sectionSlug(group.title)}`}
              end={group.end}
              className={group.to
                ? ({ isActive }) =>
                    `${styles.itemRow}${isActive ? " " + styles.isActive : ""}`
                : styles.drawerGroupTitle}
            >
              {group.to
                ? <><span className={styles.itemIcon}>{group.icon}</span><span>{navWord(group.title)}</span></>
                : navWord(group.title)}
            </NavLink>
            )}
            <div className={styles.itemList}>
              {group.items.map((item) => (
                <NavLink
                  state={START_HERE}
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) =>
                    `${styles.itemRow}${isActive || onAlso(item) ? " " + styles.isActive : ""}`
                  }
                  end={false}
                >
                  <span className={styles.itemIcon}>{item.icon}</span>
                  <span>{navWord(item.label)}</span>
                </NavLink>
              ))}
            </div>
          </div>
        ))}
        {supportLink && (
          <div className={styles.drawerGroup}>
            <NavLink
              state={START_HERE}
              to={supportLink.to}
              className={({ isActive }) =>
                `${styles.itemRow}${isActive ? " " + styles.isActive : ""}`
              }
            >
              <span className={styles.itemIcon}>{supportLink.icon}</span>
              <span>{navWord(supportLink.label)}</span>
              <CountBadge count={supportBadge} inline />
            </NavLink>
          </div>
        )}
      </div>
    </aside>
  );
}

