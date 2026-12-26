import { Fragment, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { useProfile, useSessionStatus, useStoreInfo } from "../api/account";
import { useTicketsUnread } from "../api/support";
import { canAccess } from "../lib/access";
import { getCurrentIdentity, syncPermissions } from "../lib/auth";
import { useSessionWatch } from "../lib/useSessionWatch";
import { useSignOut } from "../lib/useSignOut";
import StoreGate from "./StoreGate";
import { DisplayTimezone } from "./DisplayTimezone";
import { inDesktopApp } from "../lib/scanner";
import { recordVisit } from "../lib/recency";
import { reconcileTheme } from "../lib/theme";
import { reconcileLanguage, useT } from "../i18n";
import { AnnouncementBanner } from "./AnnouncementBanner";
import { ImpersonationBanner } from "./ImpersonationBanner";
import { MaintenanceBanner } from "./MaintenanceBanner";
import { CheckAppOnly } from "./CheckAppOnly";
import { CommandPalette } from "./CommandPalette";
import { HelpCenter } from "./HelpCenter";
import { InstallAppButton } from "./InstallAppButton";
import { NotificationBell } from "./NotificationBell";
import { SearchButton } from "./SearchButton";
import {
  CHECK_DESK_FLAG, CHECK_HOME, filterNavForRole, SUPPORT_LINK, workspaceForPath, type Workspace,
} from "./navConfig";
import {
  isAccountantSession, isMemberSession, useMyStores,
} from "../api/switchStore";
import { SlimSidebar } from "./SlimSidebar";
import SwitchStoreModal from "./SwitchStoreModal";
import ThemeToggle from "./ThemeToggle";
import { Loading } from "./ui";
import { UserMenu } from "./UserMenu";
import { WorkspaceSwitch } from "./WorkspaceSwitch";
import {
  checksAvailable, hasBackOffice, rememberedWorkspace, rememberWorkspace,
  takeFirstLanding, workspaceFor,
} from "../lib/workspace";

// App chrome wrapping every authed page: slim icon sidebar + topbar.
//
// Layout:
//
//   ┌───┬──────────────────────────────────────┐
//   │   │ Topbar (user chrome / sign-out)      │
//   │ s ├──────────────────────────────────────┤
//   │ l │ Page content (children)              │
//   │ i │                                      │
//   │ m │  (fly-out panel slides in from the   │
//   │   │   slim column when a group is        │
//   │   │   tapped — see SlimSidebar)          │
//   └───┴──────────────────────────────────────┘
//
// Groups are: Daily · Finance · Platform · Account
// (Workspace + Books merged into Daily — the day-to-day flow
// of running a store).  Each group renders as an icon in the
// 4.75rem slim column; clicking opens a fly-out with that
// group's items as colored tiles.  On mobile the slim column +
// fly-out collapse into the AppShell hamburger drawer instead,
// which renders the same data as one scrollable column.
//
// Stays inside RequireAuth in App.tsx — the shell is only
// rendered on authed routes. Login + the bare landing don't
// get the chrome.


export default function AppShell({ children }: { children: React.ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();
  const identity = getCurrentIdentity();
  // Drawer is a mobile-only concern but the state lives unconditionally
  // so the CSS class flip is the same code path on every viewport.
  const [drawerOpen, setDrawerOpen] = useState(false);

  // Pull the user's saved theme preference and apply it. The
  // inline script in index.html already restored the localStorage
  // cache for first paint; this catches the case where the user
  // toggled the theme on another device. Server wins.
  const { data: profile } = useProfile();
  // Unread ticket replies — the phone-style badge on the Support
  // nav button (polls every minute + refetch-on-focus).
  const ticketsUnread = useTicketsUnread();
  useEffect(() => {
    reconcileTheme(profile?.theme_preference);
  }, [profile?.theme_preference]);
  // Same for the person's language (UI-STANDARDS §10): the profile
  // wins over the device's last choice, so it follows them around.
  useEffect(() => {
    reconcileLanguage(profile?.language);
  }, [profile?.language]);

  // Auto-close the drawer on navigation. Without this, tapping a
  // nav link on mobile would route to the new page but leave the
  // drawer open over it. The route-change pulse is the canonical
  // "sync to external state" use of an effect — pathname is owned
  // by the router, not React state.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- close drawer when the router navigates; pathname comes from outside React state
    setDrawerOpen(false);
  }, [location.pathname]);

  // Record every authed route hit so the /app/home "Most Used"
  // strip can rank by frequency.  Skip /home itself (don't surface
  // the hub on the hub) — the strip-rank filter at the call site
  // is also enforced via the eligiblePaths set in topVisited().
  useEffect(() => {
    if (location.pathname && !location.pathname.endsWith("/home")) {
      recordVisit(location.pathname);
    }
  }, [location.pathname]);

  // Server-side revoke + local cleanup + cache wipe: see useSignOut.
  const signOut = useSignOut();
  function onSignOut() {
    void signOut();
  }

  // Store gate (PR C): a frozen or lapsed-subscription store locks its
  // users out to a re-subscribe / suspended screen. Superadmin is never
  // gated (backend returns gated=false — no store scope). While the
  // status query is loading we render the normal shell to avoid a
  // gate flash on every navigation.
  const { data: sessionStatus } = useSessionStatus();
  // A tab left open learns when its session ends and goes to sign-in.
  useSessionWatch();
  // The permission list cached at login goes stale when an admin
  // changes this person's access mid-session: the API refuses live,
  // but the nav and the route guard read the cached list, so a page
  // the API will 403 stays reachable until the access token
  // expires. session-status carries the live list; adopt it and
  // re-render so every gate reads the fresh answer.
  const livePermissions = sessionStatus?.permissions;
  const [, setPermissionsVersion] = useState(0);
  useEffect(() => {
    if (livePermissions && syncPermissions(livePermissions)) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- the cached identity lives in localStorage, outside React state; bump so the gates re-read it
      setPermissionsVersion((v) => v + 1);
    }
  }, [livePermissions]);
  // Back office or check cashing (navConfig "Workspaces"). Worked
  // out before the store gate below so the hooks run on every render.
  const role = identity?.role ?? "";
  const perms = identity?.permissions ?? [];
  const features = sessionStatus?.features;
  const userId = identity?.user_id;
  const checks = checksAvailable(role, perms, features);
  // The Check Desk Windows app is check cashing and nothing else
  // (owner, 2026-12-23): no switch, and a back office address goes to
  // check cashing.
  const deskApp = inDesktopApp();
  const backOffice = !deskApp && hasBackOffice(role, perms, features);
  const workspace = workspaceFor(location.pathname, {
    available: checks, backOffice, remembered: rememberedWorkspace(userId),
  });
  const gated = sessionStatus?.gated === true;
  // The first page after sign-in opens the view the person used last;
  // someone with nothing but check cashing always lands in it. Every
  // page after that records which view they are in.
  useEffect(() => {
    if (features === undefined) return;
    const first = takeFirstLanding();
    if (location.pathname === "/dashboard" && checks
      && (!backOffice || (first && rememberedWorkspace(userId) === "checks"))) {
      navigate(CHECK_HOME, { replace: true });
      return;
    }
    const here = workspaceForPath(location.pathname);
    if (deskApp && checks && !gated && here === "backoffice") {
      navigate(CHECK_HOME, { replace: true });
      return;
    }
    if (here && checks) rememberWorkspace(userId, here);
  }, [location.pathname, features, checks, backOffice, userId, navigate, deskApp, gated]);

  const gateReason = sessionStatus?.reason;
  // The subscription gate must let the Subscribe flow render so the user
  // can self-serve re-subscribe (Stripe Checkout). basename is "/app",
  // so the in-router path is "/subscribe". Frozen has no self-serve path,
  // so it gates every route.
  const onSubscribeFlow = location.pathname.startsWith("/subscribe");
  const showGate =
    gated && !(gateReason === "subscription" && onSubscribeFlow);
  if (showGate && (gateReason === "frozen" || gateReason === "subscription")) {
    // A superadmin impersonating a user of a gated store sees the
    // same screen the customer sees, with the way back on top: a
    // sign-out here would also drop the superadmin's own session.
    return (
      <>
        <ImpersonationBanner />
        <StoreGate
          reason={gateReason}
          storeName={sessionStatus?.store_name ?? ""}
          onSignOut={onSignOut}
        />
      </>
    );
  }

  // Nothing of the back office shows inside the Check Desk app, not
  // even while the answer is on its way.
  if (deskApp && !gated
    && (sessionStatus ? !checks : workspaceForPath(location.pathname) === "backoffice")) {
    return (
      <>
        <ImpersonationBanner />
        <CheckAppOnly
          off={sessionStatus && !features?.includes(CHECK_DESK_FLAG)}
          storeName={sessionStatus?.store_name ?? ""}
          onSignOut={onSignOut}
        />
      </>
    );
  }

  const groups = filterNavForRole(
    role, perms, features, workspace, !!sessionStatus?.impersonation,
  );
  const showSwitch = checks && backOffice;
  return (
    <div className={`app-shell${workspaceForPath(location.pathname) === "checks" ? " app-shell--desk" : ""}`}>
      <SlimSidebar
        groups={groups}
        drawerOpen={drawerOpen}
        drawerHeader={showSwitch
          ? <WorkspaceSwitch current={workspace} placement="drawer" />
          : undefined}
        supportLink={canAccess(SUPPORT_LINK.to) ? SUPPORT_LINK : undefined}
        supportBadge={ticketsUnread.data?.unread ?? 0}
      />
      <Topbar
        workspace={showSwitch ? workspace : null}
        identity={identity}
        onSignOut={onSignOut}
        onToggleDrawer={() => setDrawerOpen((v) => !v)}
      />
      <ContentColumn>
        <DisplayTimezone timezone={sessionStatus?.timezone}>
          {/* A store switch changes the store (and maybe the role)
              under the page: the switch clears the query cache, and
              the new key mounts the page afresh so nothing from the
              old store stays on screen. */}
          <Fragment key={`${identity?.store_id ?? "-"}:${identity?.role ?? "-"}`}>
            {/* The Check Desk app is on its way to Cash a check. */}
            {deskApp && !gated && workspaceForPath(location.pathname) === "backoffice"
              ? <Loading />
              : children}
          </Fragment>
        </DisplayTimezone>
      </ContentColumn>
      <button
        type="button"
        aria-hidden={!drawerOpen}
        tabIndex={-1}
        className={`app-backdrop${drawerOpen ? " is-open" : ""}`}
        onClick={() => setDrawerOpen(false)}
      />
      {/* Floating help bubble — only inside ``RequireAuth`` so
          the bottom-right CTA never bleeds onto the marketing
          landing or login pages. */}
      <CommandPalette />
      <HelpCenter />
    </div>
  );
}

function Topbar({
  workspace, identity, onSignOut, onToggleDrawer,
}: {
  /** The view in use, or null when this person has no switch. */
  workspace: Workspace | null;
  identity: ReturnType<typeof getCurrentIdentity>;
  onSignOut: () => void;
  onToggleDrawer: () => void;
}) {
  const storeInfo = useStoreInfo();
  // The server already withholds the code from employees; the
  // access check keeps the badge off for anyone who could not open
  // the referrals page it links to.
  const referralCode = canAccess("/settings/referrals")
    ? storeInfo.data?.referral_code
    : undefined;
  const t = useT();
  return (
    <header className="app-topbar">
      <button
        type="button"
        className="app-hamburger"
        aria-label={t("shell.openNavigation")}
        onClick={onToggleDrawer}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none"
          stroke="currentColor" strokeWidth="2" strokeLinecap="round"
          strokeLinejoin="round" aria-hidden="true">
          <path d="M4 6h16" />
          <path d="M4 12h16" />
          <path d="M4 18h16" />
        </svg>
      </button>
      {(isAccountantSession() || isMemberSession()) && (
        <StoreSwitchChip />
      )}
      {workspace && <WorkspaceSwitch current={workspace} placement="topbar" />}
      <SearchButton />
      <span style={topbarSpacer} />
      {!inDesktopApp() && (
        <>
          <TrialChip />
          {referralCode && <ReferralBadge code={referralCode} />}
          <InstallAppButton />
        </>
      )}
      <NotificationBell />
      <ThemeToggle />
      <UserMenu identity={identity} onSignOut={onSignOut} />
    </header>
  );
}

// Trial countdown (W-1). Present for the WHOLE trial rather than
// appearing near the end: "5 days left" on day two sets an
// expectation, while something that materialises on day four reads
// as an alarm. It is a link, not a dismissible notice — a dismissal
// is a one-time event, and the person who most needs the reminder is
// the one who dismissed it on day two.
//
// Nothing renders for a paid store: the server sends `trial: null`.
function TrialChip() {
  const session = useSessionStatus();
  const t = useT();
  const trial = session.data?.trial;
  if (!trial) return null;
  // Everyone in the store sees how long is left; only someone who
  // can actually pay gets the Subscribe link. An employee is told
  // who to ask instead of being bounced off /subscribe.
  const canPay = canAccess("/subscribe");
  const body = (
    <>
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none"
        stroke="currentColor" strokeWidth="2" strokeLinecap="round"
        strokeLinejoin="round" aria-hidden="true">
        <circle cx="12" cy="12" r="9" />
        <path d="M12 7v5l3 2" />
      </svg>
      <span className="app-trial-chip-text">
        {trial.status === "active" || trial.status === "expiring_soon"
          ? (trial.days_left === 0
              ? t("shell.trialEndsToday")
              : trial.days_left === 1
                ? t("shell.trialDayLeft")
                : t("shell.trialDaysLeft", { count: trial.days_left }))
          : t("shell.trialEnded")}
      </span>
      {canPay && <span className="app-trial-chip-cta">{t("shell.subscribe")}</span>}
    </>
  );
  const cls = `app-trial-chip is-${trial.tone}`;
  if (!canPay) {
    return (
      <span className={cls} title={t("shell.trialAskAdmin", { message: trial.message })}>
        {body}
      </span>
    );
  }
  return (
    <Link to="/subscribe" className={cls} title={t("shell.trialClickToSubscribe", { message: trial.message })}>
      {body}
    </Link>
  );
}

// Store-context chip (U-2, single-dashboard principle): shows
// which store is in view and opens the Switch Store modal. An
// accountant gets it only once their sign-in is linked to two or more stores (their own login at each,
// see the Auth INVARIANTS "Linked accountant logins"), and a store
// admin or employee once they work at two or more stores ("Store
// members"). Right after such a person signs in, the sign-in page
// sends `pickStore` and the popup opens by itself.
function StoreSwitchChip() {
  const location = useLocation();
  const [open, setOpen] = useState(
    () => (location.state as { pickStore?: boolean } | null)?.pickStore === true,
  );
  const session = useSessionStatus();
  const t = useT();
  const linked = useMyStores(true);
  if ((linked.data?.stores?.length ?? 0) < 2) return null;
  const label = session.data?.store_name || t("shell.switchStore");
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        title={t("shell.switchStore")}
        className="app-store-chip"
      >
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none"
          stroke="currentColor" strokeWidth="2" strokeLinecap="round"
          strokeLinejoin="round" aria-hidden="true">
          <path d="M3 9l1-5h16l1 5" />
          <path d="M4 9v11h16V9" />
          <path d="M9 20v-6h6v6" />
        </svg>
        <span className="app-store-chip-label">{label}</span>
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none"
          stroke="currentColor" strokeWidth="2" strokeLinecap="round"
          strokeLinejoin="round" aria-hidden="true">
          <path d="M6 9l6 6 6-6" />
        </svg>
      </button>
      <SwitchStoreModal open={open} onClose={() => setOpen(false)} />
    </>
  );
}

function ReferralBadge({ code }: { code: string }) {
  const navigate = useNavigate();
  const t = useT();
  return (
    <button
      type="button"
      onClick={() => navigate("/account/referrals")}
      title={t("shell.referralTitle", { code })}
      aria-label={t("shell.referralLabel")}
      className="app-referral-badge"
    >
      <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"
        stroke="none" aria-hidden="true">
        <path d="M2.5 8.5L5 3h14l2.5 5.5L12 21 2.5 8.5z" />
        <path d="M12 3l-2 5.5h4L12 3z" opacity="0.5" />
      </svg>
      <span className="app-referral-badge-amount">$100</span>
    </button>
  );
}

function ContentColumn({ children }: { children: React.ReactNode }) {
  return (
    <div className="app-content">
      <ImpersonationBanner />
      <MaintenanceBanner />
      <AnnouncementBanner />
      {children}
    </div>
  );
}

const topbarSpacer: React.CSSProperties = { flex: 1 };
