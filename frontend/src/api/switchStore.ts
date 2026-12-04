import { useQuery } from "@tanstack/react-query";

import { ACCOUNTANT_ROLE } from "../lib/access";
import { api } from "../lib/api";
import { getCurrentIdentity, persistLoginResponse } from "../lib/auth";
import type { components } from "./openapi";

// Owner store-switching (U-2, single-dashboard principle): an
// owner ENTERS a store and sees the exact store view their team
// sees; the Switch Store modal changes which store that one
// dashboard shows. The server sets the store-scoped cookie; we
// persist the returned claims + remember the active store so a
// silent refresh (which re-mints the base owner token) can
// re-enter it (see lib/api._silentRefresh).

export type SwitchableStoreRow = components["schemas"]["SwitchableStoreRow"];
type MyStoresResponse = components["schemas"]["MyStoresResponse"];
export type SwitchStoreResult = components["schemas"]["SwitchStoreResponse"];

export const ACTIVE_STORE_KEY = "db.owner_active_store";
const FAVORITES_KEY = "db.store_favorites";

/** True when this session can use the store switcher: a base
 *  owner login, or an owner already switched into a store. */
export function isOwnerSession(): boolean {
  const identity = getCurrentIdentity();
  return identity != null
    && (identity.role === "owner" || identity.owner_id != null);
}

/** Roles whose login may also work at further stores (Store
 *  members, Auth INVARIANTS): one login, a role at each store. */
const MEMBER_ROLES = new Set(["admin", "employee"]);

/** True for a store admin or employee who is not an owner: they may
 *  work at more than one store, so the shell asks the server which
 *  stores and shows the chip once there are two or more. */
export function isMemberSession(): boolean {
  const identity = getCurrentIdentity();
  return identity != null
    && identity.owner_id == null
    && identity.store_id != null
    && MEMBER_ROLES.has(identity.role);
}

/** True for a view-only accountant. Their switch (linked logins)
 *  lists only the stores the sign-in is linked to, so the shell
 *  shows the chip once there are two or more. */
export function isAccountantSession(): boolean {
  return getCurrentIdentity()?.role === ACCOUNTANT_ROLE;
}

export function useMyStores(enabled: boolean) {
  return useQuery<MyStoresResponse>({
    enabled,
    queryKey: ["auth", "my-stores"],
    queryFn: () => api<MyStoresResponse>("/api/v2/auth/my-stores"),
  });
}

/** U-5a: add a NEW store under the owner's umbrella (the modal's
 *  "+" button). Returns the created row; the caller usually enters
 *  it right away via switchStore(). */
export async function addOwnerStore(body: {
  name: string;
  business_type: string;
  phone?: string;
  address?: string;
}): Promise<SwitchableStoreRow> {
  return api<SwitchableStoreRow>("/api/v2/auth/my-stores", {
    method: "POST", json: body,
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
    // Owners keep their refresh row; an accountant's switch moves
    // the session onto another login's row (the PWA fallback
    // follows it via persistLoginResponse).
    refresh_jti: body.refresh_jti ?? undefined,
  });
  // An owner's base token, and a store member's own-store token,
  // need the chosen store re-entered after a silent refresh. An
  // accountant's switch moved the refresh row itself, so a refresh
  // already lands in the chosen store.
  if (body.owner_id != null || MEMBER_ROLES.has(body.role)) {
    try {
      window.localStorage.setItem(ACTIVE_STORE_KEY, String(body.store_id));
    } catch { /* per-device convenience only */ }
  }
  return body;
}

/** Leave the store context: forget the remembered store and let a
 *  refresh re-mint the base owner token (server persists no switch
 *  state — see Auth INVARIANTS.md). */
export async function returnToOwnerView(): Promise<void> {
  try {
    window.localStorage.removeItem(ACTIVE_STORE_KEY);
  } catch { /* ignore */ }
  const resp = await fetch("/api/v2/auth/refresh", {
    method: "POST", credentials: "include",
  });
  if (resp.ok) {
    const body: unknown = await resp.json();
    if (typeof body === "object" && body
        && typeof (body as { user_id?: unknown }).user_id === "number") {
      persistLoginResponse(body as Parameters<typeof persistLoginResponse>[0]);
    }
  }
}

/** Owner just logged in (U-4a, single-dashboard rule): drop them
 *  straight into a store so their landing view is the same one
 *  their team sees. Preference: the store remembered on this
 *  device → the owner's home store → the first switchable store.
 *  Returns false when the owner has no active stores (legacy
 *  connect-code owners) — the caller falls back to the owner
 *  overview. */
export async function autoEnterOwnerStore(): Promise<boolean> {
  let rows: SwitchableStoreRow[];
  try {
    const body = await api<MyStoresResponse>("/api/v2/auth/my-stores");
    rows = body.stores;
  } catch {
    return false;
  }
  if (rows.length === 0) return false;
  const remembered = rememberedStoreId();
  const target =
    rows.find((s) => s.store_id === remembered)
    ?? rows.find((s) => s.is_home)
    ?? rows[0];
  try {
    await switchStore(target.store_id);
    return true;
  } catch {
    return false;
  }
}

/** A store admin or employee just signed in. One store: nothing
 *  to do. More: enter the store this device remembers, else ask
 *  which one (the owner, 2026-12-04: "login ke baad store chunna").
 *  Returns "pick" when the caller should open the store picker. */
export async function afterMemberLogin(): Promise<"none" | "pick"> {
  if (!isMemberSession()) return "none";
  let rows: SwitchableStoreRow[];
  try {
    const body = await api<MyStoresResponse | undefined>("/api/v2/auth/my-stores");
    rows = body?.stores ?? [];
  } catch {
    return "none";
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
