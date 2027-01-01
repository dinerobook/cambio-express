// Theme helpers — applies dark/light to the document, caches the
// choice in localStorage, and reconciles with the server-side
// User.theme_preference on first profile fetch.
//
// Two layers of persistence:
//   1. Per-device cache (``localStorage``) — restored by the inline
//      script in index.html before first paint so reloads don't
//      flash. Also keeps logged-out pages on the right theme.
//   2. Per-user setting (``User.theme_preference`` via PUT
//      /api/v2/auth/profile) — follows the user across browsers
//      and devices.
//
// The two converge in ``reconcileTheme()``: when we load a fresh
// profile payload, we apply the server's preference (it wins) AND
// rewrite the local cache so the next reload uses it.

import { useSyncExternalStore } from "react";

export type Theme = "dark" | "light";

const STORAGE_KEY = "dinerobook.theme";

function isTheme(v: string | null): v is Theme {
  return v === "dark" || v === "light";
}

export function getCurrentTheme(): Theme {
  const attr = document.documentElement.getAttribute("data-theme");
  return isTheme(attr) ? attr : "dark";
}

// Browser chrome colour (mobile address bar, installed-app title
// bar) per theme: the --db-bg value of each palette in
// static/design-tokens.css, so the bar matches the page behind it.
// index.html's before-paint script sets the same light value.
export const THEME_CHROME_COLOR: Record<Theme, string> = {
  dark: "#0b0d12",
  light: "#fafafa",
};

const watching = new Set<() => void>();

/** The theme on screen now, whoever changed it: the top bar, the
 *  Settings page, or the person's choice on another device. */
export function useTheme(): Theme {
  return useSyncExternalStore((changed) => {
    watching.add(changed);
    return () => { watching.delete(changed); };
  }, getCurrentTheme);
}

export function applyTheme(theme: Theme): void {
  document.documentElement.setAttribute("data-theme", theme);
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", THEME_CHROME_COLOR[theme]);
  try {
    window.localStorage.setItem(STORAGE_KEY, theme);
  } catch {
    /* localStorage blocked / quota — toggle still works for the
       current page, it just won't survive a reload. */
  }
  watching.forEach((changed) => { changed(); });
}

// Called after a profile fetch lands. If the server says something
// different from what we have on the device, the server wins —
// that matches the "preference follows the user across devices"
// model. Logged-out / pre-fetch state stays on the local cache.
export function reconcileTheme(serverPreference: Theme | undefined): void {
  if (!serverPreference) return;
  if (getCurrentTheme() !== serverPreference) {
    applyTheme(serverPreference);
  }
}
