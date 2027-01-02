import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import type { getCurrentIdentity } from "../lib/auth";
import { canAccess } from "../lib/access";
import { useT } from "../i18n";
import { useWhatsNew } from "../lib/useWhatsNew";
import { RolePill } from "./RolePill";
import { WhatsNewModal } from "./WhatsNewModal";
import { Pill } from "./ui";
import styles from "./UserMenu.module.css";

// Topbar user menu — circular avatar button → fade-scale-in
// dropdown with Settings / Notifications / What's new / Sign out. Settings (the
// person's Profile and Security tabs) opens only from here (owner,
// 2026-12-04: not in the sidebar's Account). Mirrors the
// legacy Jinja `base.html` chrome (PR pre-SPA-migration) where
// the avatar dropdown was the only entry point to the per-user
// account screens.
//
// Built on Radix DropdownMenu (UI-STANDARDS §5: overlay behavior
// comes from a headless primitive, never hand-rolled) — Radix
// owns outside-click, Escape, focus return, and arrow-key
// navigation. The panel keeps the CSS fade-scale-in via the
// `.ds-popover` class from `components/ui/ui.css`, which honors
// `prefers-reduced-motion` through the global rule in
// `src/styles.css`.

type Identity = ReturnType<typeof getCurrentIdentity>;

export function UserMenu({
  identity, onSignOut,
}: {
  identity: Identity;
  onSignOut: () => void;
}) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const t = useT();
  const news = useWhatsNew();

  const username = identity?.username || "";
  const initial = (username[0] || "·").toUpperCase();
  const role = identity?.role || "";
  const menuLabel = t("shell.userMenu", { name: username || t("shell.currentUser") });

  return (
    <>
    <DropdownMenu.Root open={open} onOpenChange={setOpen}>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          className={styles.avatarBtn}
          aria-label={news.unread ? `${menuLabel}. ${t("whatsNew.unread")}` : menuLabel}
        >
          <span className={styles.avatar}>{initial}</span>
          {news.unread > 0 && (
            <span className={styles.newsDot} aria-hidden="true" data-testid="news-dot" />
          )}
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          className={`${styles.dropdown} ds-popover`}
          align="end"
          sideOffset={6}
        >
          <div className={styles.identityRow}>
            <div className={styles.username}>{username || "—"}</div>
            {role && (
              <RolePill role={role} />
            )}
          </div>
          <DropdownMenu.Separator className={styles.divider} />
          <DropdownMenu.Item
            className={styles.item}
            onSelect={() => navigate("/settings/profile")}
          >
            <SettingsIcon />
            <span>{t("shell.settings")}</span>
          </DropdownMenu.Item>
          {/* Only for someone who may open the page: a platform login has
              no store emails to choose (no access, no control). */}
          {canAccess("/account/notifications") && (
            <DropdownMenu.Item
              className={styles.item}
              onSelect={() => navigate("/account/notifications")}
            >
              <BellIcon />
              <span>{t("shell.notifications")}</span>
            </DropdownMenu.Item>
          )}
          <DropdownMenu.Item className={styles.item} onSelect={news.show}>
            <SparkIcon />
            <span>{t("whatsNew.title")}</span>
            {news.unread > 0 && (
              <span className={styles.itemEnd}>
                <Pill tone="accent">{t("whatsNew.new")}</Pill>
              </span>
            )}
          </DropdownMenu.Item>
          <DropdownMenu.Separator className={styles.divider} />
          <DropdownMenu.Item
            className={`${styles.item} ${styles.signOut}`}
            onSelect={onSignOut}
          >
            <SignOutIcon />
            <span>{t("shell.signOut")}</span>
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
    <WhatsNewModal
      open={news.open} onClose={news.close}
      entries={news.entries} marked={news.marked}
    />
    </>
  );
}

function SettingsIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
         stroke="currentColor" strokeWidth="2" strokeLinecap="round"
         strokeLinejoin="round" aria-hidden>
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h0a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h0a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v0a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
    </svg>
  );
}

function BellIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
         stroke="currentColor" strokeWidth="2" strokeLinecap="round"
         strokeLinejoin="round" aria-hidden>
      <path d="M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" />
      <path d="M13.73 21a2 2 0 0 1-3.46 0" />
    </svg>
  );
}

function SparkIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
         stroke="currentColor" strokeWidth="2" strokeLinecap="round"
         strokeLinejoin="round" aria-hidden>
      <path d="M12 3l1.9 5.1a3 3 0 0 0 1.8 1.8L21 12l-5.3 2.1a3 3 0 0 0-1.8 1.8L12 21l-1.9-5.1a3 3 0 0 0-1.8-1.8L3 12l5.3-2.1a3 3 0 0 0 1.8-1.8z" />
    </svg>
  );
}

function SignOutIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
         stroke="currentColor" strokeWidth="2" strokeLinecap="round"
         strokeLinejoin="round" aria-hidden>
      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
      <polyline points="16 17 21 12 16 7" />
      <line x1="21" y1="12" x2="9" y2="12" />
    </svg>
  );
}
