import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  favoriteStoreIds, switchStore, toggleFavoriteStore, useMyStores,
} from "../api/switchStore";
import { useT } from "../i18n";
import { homePathFor } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import {
  Alert, Button, EmptyState, ErrorState, Input, Loading, Modal, Pill,
  useToast,
} from "./ui";
import styles from "./SwitchStoreModal.module.css";

// The one Switch Store popup (U-2 — single-dashboard principle):
// search by name or address, favorites (per-device), active-store
// radio. Picking a store swaps the whole session into that store
// and lands on the person's home page there.
//
// A store admin or employee who works at more than one store (Store
// members) sees their own store and the further ones; an accountant
// sees the stores their sign-in is linked to (their own login at
// each store, see the Auth INVARIANTS "Linked accountant logins").
// Nobody adds a store from here.

export default function SwitchStoreModal({
  open, onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const t = useT();
  return (
    <Modal open={open} onClose={onClose} title={t("shell.switchStore")}>
      {open && <SwitchStoreBody onClose={onClose} />}
    </Modal>
  );
}

function SwitchStoreBody({ onClose }: { onClose: () => void }) {
  const t = useT();
  const stores = useMyStores(true);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const [q, setQ] = useState("");
  const [tab, setTab] = useState<"all" | "favorites">("all");
  const [favs, setFavs] = useState(favoriteStoreIds);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const rows = (stores.data?.stores ?? []).filter((s) => {
    if (tab === "favorites" && !favs.has(s.store_id)) return false;
    const needle = q.trim().toLowerCase();
    if (!needle) return true;
    return s.name.toLowerCase().includes(needle)
      || s.address.toLowerCase().includes(needle);
  });
  const favCount = (stores.data?.stores ?? [])
    .filter((s) => favs.has(s.store_id)).length;

  async function enter(storeId: number) {
    setBusy(true);
    setError(null);
    try {
      const result = await switchStore(storeId);
      qc.clear();  // every cached query belonged to the old scope
      toast({
        message: t("switchStore.nowViewing", { name: result.store_name }),
        tone: "success",
      });
      onClose();
      navigate(homePathFor({ role: result.role, permissions: result.permissions }));
    } catch (err) {
      setError(apiErrorMessage(err, t("switchStore.couldNotSwitch")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={styles.body}>
      {error && <Alert tone="error">{error}</Alert>}
      <Input
        type="search"
        placeholder={t("switchStore.search")}
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      <div className={styles.tabsRow}>
        <Button
          size="sm"
          tone={tab === "all" ? "primary" : "secondary"}
          onClick={() => setTab("all")}
        >
          {t("switchStore.allStores", { count: stores.data?.stores.length ?? 0 })}
        </Button>
        <Button
          size="sm"
          tone={tab === "favorites" ? "primary" : "secondary"}
          onClick={() => setTab("favorites")}
        >
          {t("switchStore.favorites", { count: favCount })}
        </Button>
      </div>
      {stores.isLoading && <Loading />}
      {stores.isError && (
        <ErrorState
          message={t("switchStore.loadError")}
          onRetry={() => { void stores.refetch(); }}
        />
      )}
      {stores.data && rows.length === 0 && (
        <EmptyState
          title={tab === "favorites"
            ? t("switchStore.noFavorites") : t("switchStore.noMatch")}
          body={
            tab === "favorites"
              ? t("switchStore.starHint")
              : t("switchStore.tryAnother")
          }
        />
      )}
      <div className={styles.list}>
        {rows.map((s) => (
          <div
            key={s.store_id}
            className={s.is_current
              ? `${styles.row} ${styles.rowCurrent}` : styles.row}
          >
            <button
              type="button"
              className={styles.rowMain}
              disabled={busy || s.is_current}
              onClick={() => { void enter(s.store_id); }}
            >
              <span className={styles.rowName}>
                {s.name}
                {s.is_current && (
                  <Pill tone="success">{t("switchStore.current")}</Pill>
                )}
              </span>
              {s.address && (
                <span className={styles.rowAddress} title={s.address}>{s.address}</span>
              )}
            </button>
            <button
              type="button"
              className={favs.has(s.store_id)
                ? `${styles.star} ${styles.starOn}` : styles.star}
              aria-label={favs.has(s.store_id)
                ? t("switchStore.unfavorite", { name: s.name })
                : t("switchStore.favorite", { name: s.name })}
              onClick={() =>
                setFavs(new Set(toggleFavoriteStore(s.store_id)))
              }
            >
              ★
            </button>
            <span
              aria-hidden="true"
              className={s.is_current
                ? `${styles.radio} ${styles.radioOn}` : styles.radio}
            />
          </div>
        ))}
      </div>
    </div>
  );
}
