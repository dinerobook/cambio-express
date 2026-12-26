import { useQuery } from "@tanstack/react-query";

import { ACCOUNTANT_ROLE } from "../lib/access";
import { api } from "../lib/api";
import { getCurrentIdentity, persistLoginResponse } from "../lib/auth";
import { inDesktopApp } from "../lib/scanner";
import type { components } from "./openapi";

// Store switching: one login that works at several stores (a store
// admin or employee with member rows, or an accountant's linked
// logins) picks which store the one dashboard shows. The server sets
// the store-scoped cookie; we persist the returned claims and remember
// the active store so a silent refresh (which re-mints the person's
// own store) can re-enter it (see lib/api._silentRefresh). The key
// keeps its old name so devices keep the store they remembered.

export type SwitchableStoreRow = components["schemas"]["SwitchableStoreRow"];
type MyStoresResponse = components["schemas"]["MyStoresResponse"];
export type SwitchStoreResult = components["schemas"]["SwitchStoreResponse"];

export const ACTIVE_STORE_KEY = "db.owner_active_store";
const FAVORITES_KEY = "db.store_favorites";

/** Roles whose login may also work at further stores (Store
 *  members, Auth INVARIANTS): one login, a role at each store. */
const MEMBER_ROLES = new Set(["admin", "employee"]);

/** True for a store admin or employee: they may work at more than
 *  one store, so the shell asks the server which stores and shows the
 *  chip once there are two or more. */
export function isMemberSession(): boolean {
  const identity = getCurrentIdentity();
  return identity != null
    && identity.store_id != null
    && MEMBER_ROLES.has(identity.role);
}

/** True for a view-only accountant. Their switch (linked logins)
 *  lists only the stores the sign-in is linked to, so the shell
 *  shows the chip once there are two or more. */
export function isAccountantSession(): boolean {
  return getCurrentIdentity()?.role === ACCOUNTANT_ROLE;
}

/** The stores to switch between. The Check Desk Windows app is check
 *  cashing only, so there it is the stores that have it. */
const myStores = () => api<MyStoresResponse | undefined>(
  `/api/v2/auth/my-stores${inDesktopApp() ? "?app=check_desk" : ""}`,
);

export function useMyStores(enabled: boolean) {
  return useQuery<MyStoresResponse>({
    enabled,
    queryKey: ["auth", "my-stores"],
    queryFn: async () => (await myStores()) ?? { stores: [] },
  });
}

export async function switchStore(
  storeId: number,
): Promise<SwitchStoreResult> {
  const body = await api<SwitchStoreResult>("/api/v2/auth/switch-store", {
    method: "POST", json: { store_id: storeId },
  });
  persistLoginResponse({
    ...body,
    // A member keeps their refresh row; an accountant's switch moves
    // the session onto another login's row (the PWA fallback
    // follows it via persistLoginResponse).
    refresh_jti: body.refresh_jti ?? undefined,
  });
  // A store member's own-store token needs the chosen store
  // re-entered after a silent refresh. An accountant's switch moved
  // the refresh row itself, so a refresh already lands in the chosen
  // store.
  if (MEMBER_ROLES.has(body.role)) rememberStore(body.store_id);
  return body;
}

function rememberStore(storeId: number): void {
  try {
    window.localStorage.setItem(ACTIVE_STORE_KEY, String(storeId));
  } catch { /* per-device convenience only */ }
}

/** A store admin or employee just signed in. One store: nothing
 *  to do. More: enter the store this device remembers, else ask
 *  which one (the owner, 2026-12-04: "login ke baad store chunna").
 *  Returns "pick" when the caller should open the store picker. */
export async function afterMemberLogin(): Promise<"none" | "pick"> {
  if (!isMemberSession()) return "none";
  let rows: SwitchableStoreRow[];
  try {
    rows = (await myStores())?.stores ?? [];
  } catch {
    return "none";
  }
  // On Check Desk the sign-in may land in a further store, the one with
  // check cashing: a silent refresh must come back to it.
  const landed = getCurrentIdentity()?.store_id;
  if (inDesktopApp() && landed != null && !rows.some((s) => s.store_id === rememberedStoreId())) {
    rememberStore(landed);
    return rows.length < 2 ? "none" : "pick";
  }
  if (rows.length < 2) return "none";
  const remembered = rememberedStoreId();
  const target = rows.find((s) => s.store_id === remembered);
  if (!target) return "pick";
  if (target.is_current) return "none";
  try {
    await switchStore(target.store_id);
    return "none";
  } catch {
    return "pick";
  }
}

export function rememberedStoreId(): number | null {
  try {
    const raw = window.localStorage.getItem(ACTIVE_STORE_KEY);
    const id = raw != null ? Number(raw) : NaN;
    return Number.isFinite(id) && id > 0 ? id : null;
  } catch {
    return null;
  }
}

// ── Favorite stores (per-device convenience) ─────────────────

export function favoriteStoreIds(): Set<number> {
  try {
    const raw = window.localStorage.getItem(FAVORITES_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return new Set(
      Array.isArray(parsed)
        ? parsed.filter((v): v is number => typeof v === "number")
        : [],
    );
  } catch {
    return new Set();
  }
}

export function toggleFavoriteStore(storeId: number): Set<number> {
  const favs = favoriteStoreIds();
  if (favs.has(storeId)) favs.delete(storeId);
  else favs.add(storeId);
  try {
    window.localStorage.setItem(FAVORITES_KEY, JSON.stringify([...favs]));
  } catch { /* ignore */ }
  return favs;
}
