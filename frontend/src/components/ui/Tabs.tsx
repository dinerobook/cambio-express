import { useLayoutEffect, useRef, type ReactNode } from "react";
import { NavLink } from "react-router-dom";

import { canAccess } from "../../lib/access";
import { fmtNumber } from "../../lib/formatters";
import { SAME_PAGE } from "../../lib/places";
import { InfoTip } from "./InfoTip";
import styles from "./Tabs.module.css";

/** Horizontal tab bar for splitting long pages into logical areas.
 *
 *  Two flavors:
 *
 *  ```tsx
 *  // URL-routed (preferred for top-level admin pages — deep-linkable,
 *  // browser back button works correctly):
 *  <TabsBar>
 *    <TabsLink to="/settings/profile">Profile</TabsLink>
 *    <TabsLink to="/settings/general">General</TabsLink>
 *    <TabsLink to="/settings/billing">Billing</TabsLink>
 *  </TabsBar>
 *  // ...then render <Outlet /> below for the active sub-route.
 *
 *  // Local-state (for in-page tabs that don't deserve their own URL,
 *  // e.g. swappable panels on a dashboard widget):
 *  <TabsBar>
 *    <TabsButton active={tab === "a"} onClick={() => setTab("a")}>A</TabsButton>
 *    <TabsButton active={tab === "b"} onClick={() => setTab("b")}>B</TabsButton>
 *  </TabsBar>
 *  ```
 *
 *  Visual language matches the rest of the kit: hover lightens the
 *  background, active gets a neon underline + neon-tinted text,
 *  `:focus-visible` adds the 2px neon outline.  Horizontal scroll
 *  on overflow so 6+ tabs on a narrow phone don't wrap.
 */
export function TabsBar({
  children, wrap = false, tip, tipLabel,
}: {
  children: ReactNode;
  /** Explains the OPEN tab, behind an (i) beside the strip. "" on a tab
   *  that needs none, where another one has it: the strip stays the same
   *  one, and the cursor on it. */
  tip?: string;
  tipLabel?: string;
  /** Let the tabs wrap onto a second line instead of scrolling
   *  sideways — for a strip inside a popup or box, where a hidden
   *  last tab ("Money orders") was reachable only by a 4px scrollbar. */
  wrap?: boolean;
}) {
  const ref = useRef<HTMLElement>(null);
  const pill = useRef<HTMLSpanElement>(null);
  // On a phone the strip scrolls sideways: bring the open tab into
  // view, so Settings → Billing never opens with "Billing" off-screen
  // and no sign of which tab this is (QA, 2026-12-03). Only the strip
  // scrolls, never the page. Watches the tabs' own active marks, so it
  // follows a route change and a state tab alike.
  useLayoutEffect(() => {
    const bar = ref.current;
    if (!bar || wrap) return;
    const reveal = () => {
      const active = bar.querySelector<HTMLElement>('[aria-current="page"], [aria-selected="true"]');
      placePill(bar, pill.current, active);
      if (!active) return;
      const b = bar.getBoundingClientRect();
      const a = active.getBoundingClientRect();
      if (a.left < b.left) bar.scrollLeft -= b.left - a.left + 16;
      else if (a.right > b.right) bar.scrollLeft += a.right - b.right + 16;
    };
    reveal();
    const watch = new MutationObserver(reveal);
    watch.observe(bar, {
      subtree: true, childList: true,
      attributes: true, attributeFilter: ["aria-current", "aria-selected"],
    });
    // The pill is measured: a new width (the window, a count that
    // grew) places it again.
    const resized = new ResizeObserver(() => placePill(
      bar, pill.current, bar.querySelector<HTMLElement>(`.${styles.isActive}`),
    ));
    resized.observe(bar);
    for (const tab of bar.querySelectorAll('[role="tab"]')) resized.observe(tab);
    const box = pill.current;
    return () => {
      watch.disconnect();
      resized.disconnect();
      if (box && bar.dataset.pill !== undefined) {
        lastPill = {
          tabs: bar.textContent, at: box.dataset.at, when: performance.now(),
          left: box.style.left, right: box.style.right,
        };
      }
    };
  }, [wrap]);
  const bar = (
    <nav
      ref={ref} role="tablist"
      className={[styles.bar, wrap && styles.barWrap, tip == null && "ds-tabs"].filter(Boolean).join(" ")}
    >
      {!wrap && <span ref={pill} className={styles.pill} aria-hidden="true" />}
      {children}
    </nav>
  );
  return tip != null ? (
    <div className={`${styles.tipRow} ds-tabs`}>
      {bar}
      {tip !== "" && <InfoTip text={tip} label={tipLabel} />}
    </div>
  ) : bar;
}


/** Where the pill stood in the strip that just left the page. A tab
 *  with an address of its own opens a new page, strip and all: the same
 *  strip coming right back slides from there. */
let lastPill: {
  tabs: string | null; at: string | undefined; when: number; left: string; right: string;
} | null = null;
const SAME_STRIP_MS = 3000;

/** Puts the green box behind the open tab. It slides only from one tab
 *  to another: the first time, and when only a width changed, it is
 *  simply there. Until it is placed the tab paints itself. */
function placePill(bar: HTMLElement, pill: HTMLElement | null, tab: HTMLElement | null) {
  if (!pill) return;
  if (!tab || tab.offsetWidth === 0) {
    delete bar.dataset.pill;
    return;
  }
  if (bar.dataset.pill === undefined && lastPill?.tabs === bar.textContent
    && performance.now() - lastPill.when < SAME_STRIP_MS) {
    pill.style.left = lastPill.left;
    pill.style.right = lastPill.right;
    pill.dataset.at = lastPill.at;
    bar.dataset.pill = "";
    void pill.offsetWidth; // drawn there first, then it moves
  }
  const left = `${tab.offsetLeft}px`;
  const right = `${bar.clientWidth - tab.offsetLeft - tab.offsetWidth}px`;
  const before = bar.dataset.pill === undefined ? null : Number(pill.dataset.at);
  const at = [...bar.querySelectorAll('[role="tab"]')].indexOf(tab);
  // Nothing new: a slide on its way is left alone.
  if (before === at && pill.style.left === left && pill.style.right === right) return;
  pill.dataset.slide = before === null || before === at ? "" : before < at ? "right" : "left";
  pill.dataset.at = String(at);
  pill.style.left = left;
  pill.style.right = right;
  bar.dataset.pill = "";
}

/** URL-routed tab.  Wraps NavLink so React Router computes the
 *  active state automatically based on the current pathname.
 *
 *  A tab whose route the person cannot open is not rendered at all
 *  (`lib/access.ts`) — an empty tab is the bug this rule exists to
 *  prevent. Callers don't need their own role checks. */
export function TabsLink({
  to, children, end = false,
}: {
  to: string;
  children: ReactNode;
  /** Pass `end` for tabs whose URL is a prefix of another tab's URL
   *  (e.g. an "Overview" tab at `/foo` would otherwise match every
   *  `/foo/*` sub-route).  Defaults to false to match React Router 7
   *  NavLink behavior. */
  end?: boolean;
}) {
  if (!canAccess(to)) return null;
  return (
    <NavLink
      to={to}
      end={end}
      state={SAME_PAGE}
      role="tab"
      className={({ isActive }) =>
        `${styles.tab}${isActive ? " " + styles.isActive : ""}`
      }
    >
      {children}
    </NavLink>
  );
}


/** Local-state tab.  Use when the URL shouldn't change between
 *  panels (in-page widget tabs, etc.). */
export function TabsButton({
  active, onClick, count, todo = false, children,
}: {
  active: boolean;
  onClick: () => void;
  /** How many rows are behind the tab, after its word. */
  count?: number;
  /** They wait for somebody: the number is amber while there are any. */
  todo?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={`${styles.tab}${active ? " " + styles.isActive : ""}`}
    >
      {children}
      {count != null && (
        <>
          {" "}
          <span className={styles.count} data-todo={(todo && count > 0) || undefined}>
            {fmtNumber(count)}
          </span>
        </>
      )}
    </button>
  );
}
