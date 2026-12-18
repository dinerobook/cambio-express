import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  forcePasswordReset,
  resetUser2FA,
  revokeUserSessions,
  toggleUserActive,
  useSuperadminUsers,
  type SuperadminUserRow,
} from "../api/superadmin";
import { RolePill } from "../components/RolePill";
import { canAccess } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { startImpersonation } from "../lib/impersonation";
import { formatDate } from "../lib/datetime";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Alert,
  Card,
  ConfirmDialog,
  DataTable,
  Input,
  PageHeader,
  PageShell,
  Pill,
  RowActions,
  useToast,
  type DataColumn,
} from "../components/ui";
import styles from "./SuperadminUsers.module.css";
import { PageCrumbs } from "../components/PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import { t as translate, tn, useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";

type UserAction =
  | "turnOff" | "turnOn" | "reset2fa" | "resetpw" | "impersonate" | "revokesessions";

// The Users tab lists store logins only; the superadmin and the team
// are on the Team tab (owner, 2026-12-05). One search box looks in every
// field: name, sign-in name, email, phone, role, address, ZIP, store
// (owner, 2026-12-08: "store aur role filter k dropdown hata do").

// Each confirm asks a question that names the person and says in
// plain words what happens (audit 2026-12-17: no "Toggle user").
const CONFIRM_TITLES: Record<UserAction, MessageKey> = {
  turnOff: "saUsers.titleTurnOff",
  turnOn: "saUsers.titleTurnOn",
  reset2fa: "saUsers.titleReset2fa",
  resetpw: "saUsers.titleResetPw",
  revokesessions: "saUsers.titleRevoke",
  impersonate: "saUsers.titleImpersonate",
};

const CONFIRM_MESSAGES: Record<UserAction, MessageKey> = {
  turnOff: "saUsers.confirmTurnOff",
  turnOn: "saUsers.confirmTurnOn",
  reset2fa: "saUsers.confirmReset2fa",
  resetpw: "saUsers.confirmResetPw",
  impersonate: "saUsers.confirmImpersonate",
  revokesessions: "saUsers.confirmRevoke",
};

// The confirm button says the action it runs.
const CONFIRM_LABELS: Record<UserAction, MessageKey> = {
  turnOff: "saUsers.disable",
  turnOn: "saUsers.enable",
  reset2fa: "saUsers.reset2fa",
  resetpw: "saUsers.titleResetPw",
  impersonate: "saUsers.impersonate",
  revokesessions: "saUsers.titleRevoke",
};

// What locks someone out or takes their session asks in red.
const DANGER: ReadonlySet<UserAction> = new Set(["turnOff", "impersonate", "revokesessions"]);

const nameOf = (u: SuperadminUserRow) => u.full_name || u.username;

export default function SuperadminUsers() {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  // The search and page live in the URL (shareable, back/forward
  // restore them); the box applies as you type (300ms debounce,
  // 2-char minimum).
  const filters = useUrlFilterState(
    { q: "" },
    { pageSizeKey: "superadmin-users" },
  );
  const q = filters.params.q.trim();
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  // A temporary password belongs to the list it was made on: a new
  // search or page hides it (it was shown once, by design).
  const view = `${q}|${filters.page}|${filters.perPage}`;
  const [tempPw, setTempPw] = useState<{
    name: string; password: string; view: string;
  } | null>(null);
  const [confirmAction, setConfirmAction] = useState<{
    userId: number; name: string; action: UserAction;
  } | null>(null);

  const listQuery = { q: q.length >= 2 ? q : undefined };
  const { data, isLoading, isError, error: fetchError, refetch } =
    useSuperadminUsers({
      ...listQuery, page: filters.page, perPage: filters.perPage,
    });

  function refresh() {
    // The store pages list these logins too.
    void qc.invalidateQueries({ queryKey: ["superadmin"] });
  }

  async function doAction() {
    if (!confirmAction) return;
    const { userId, name, action } = confirmAction;
    setBusyId(userId);
    setError(null);
    setTempPw(null);
    try {
      if (action === "turnOff" || action === "turnOn") {
        const res = await toggleUserActive(userId);
        toast({
          message: res.is_active ? t("saUsers.enabled") : t("saUsers.disabled"),
          tone: "success",
        });
        refresh();
      } else if (action === "reset2fa") {
        await resetUser2FA(userId);
        toast({ message: t("saUsers.tfaCleared"), tone: "success" });
        refresh();
      } else if (action === "resetpw") {
        const res = await forcePasswordReset(userId);
        setTempPw({ name, password: res.temp_password, view });
        toast({ message: t("saUsers.pwReset"), tone: "success" });
        refresh();
      } else if (action === "impersonate") {
        await startImpersonation(userId);
        return;
      } else if (action === "revokesessions") {
        const res = await revokeUserSessions(userId);
        toast({
          message: res.revoked_count > 0
            ? tn("saUsers.revoked", res.revoked_count, fmtNumber)
            : t("saUsers.noSessions"),
          tone: "success",
        });
        refresh();
      }
    } catch (err) {
      setError(apiErrorMessage(err, t("saUsers.actionFailed")));
    } finally {
      setBusyId(null);
      setConfirmAction(null);
    }
  }

  const shownPw = tempPw && tempPw.view === view ? tempPw : null;
  // A row opens the person's store page on its Users tab (UI-STANDARDS
  // §7 "Opening a row"), for whoever may open store pages.
  const canOpenStore = canAccess("/superadmin/stores/0/drill");

  return (
    <PageShell>
      <PageCrumbs />

      <PageHeader
        title={navWord("Users")}
        subtitle={data ? tn("saUsers.users", data.total, fmtNumber) : "—"}
      />

      {error && <Alert tone="error">{error}</Alert>}

      {shownPw && (
        <Alert tone="success">
          <div className={styles.tempPwLabel}>
            {t("saUsers.tempPw", { name: shownPw.name })}
          </div>
          <div className={styles.tempPw}>{shownPw.password}</div>
        </Alert>
      )}

      <Card>
        <DataTable
          toolbar={(
            <>
              <Input
                type="search"
                value={filters.draft.q ?? filters.params.q}
                placeholder={t("saUsers.search")}
                aria-label={t("saUsers.searchLabel")}
                onChange={(e) => filters.debounced("q", e.target.value)}
              />
            </>
          )}
          columns={userColumns({
            busyId,
            onAction: (u, action) =>
              setConfirmAction({ userId: u.id, name: nameOf(u), action }),
          })}
          rows={data?.rows}
          rowKey={(u) => u.id}
          onRowClick={canOpenStore
            ? (u) => {
              if (u.store_id != null) navigate(`/superadmin/stores/${u.store_id}/drill?tab=users`);
            }
            : undefined}
          rowLabel={(u) => t("common.openNamed", { name: nameOf(u) })}
          isLoading={isLoading} isError={isError} error={fetchError}
          onRetry={() => { void refetch(); }}
          emptyTitle={t("saUsers.empty")}
          page={data && {
            page: data.page, totalPages: data.total_pages, total: data.total,
            onPage: filters.setPage,
            perPage: filters.perPage, onPerPage: filters.setPerPage,
          }}
        />
      </Card>

      <ConfirmDialog
        open={confirmAction != null}
        title={confirmAction
          ? t(CONFIRM_TITLES[confirmAction.action], { name: confirmAction.name }) : ""}
        message={confirmAction
          ? t(CONFIRM_MESSAGES[confirmAction.action], { name: confirmAction.name })
          : ""}
        confirmLabel={confirmAction ? t(CONFIRM_LABELS[confirmAction.action]) : ""}
        confirmTone={confirmAction && DANGER.has(confirmAction.action) ? "danger" : "primary"}
        busy={busyId != null}
        onConfirm={() => { void doAction(); }}
        onCancel={() => setConfirmAction(null)}
      />

    </PageShell>
  );
}


function userColumns({ busyId, onAction }: {
  busyId: number | null;
  onAction: (user: SuperadminUserRow, action: UserAction) => void;
}): DataColumn<SuperadminUserRow>[] {
  const t = translate;
  return [
    {
      key: "user", header: t("saUsers.colUser"),
      render: (u) => (
        <div>
          <div className={styles.userName}>{nameOf(u)}</div>
          <div className={styles.userMeta}>
            {u.username}
            {u.email ? ` · ${u.email}` : ""}
          </div>
        </div>
      ),
    },
    { key: "role", header: t("saUsers.role"), render: (u) => <RolePill role={u.role} /> },
    {
      key: "store", header: t("saUsers.colStore"),
      render: (u) => (
        <div>
          {u.store_name
            ? <span>{u.store_name}</span>
            : <span className={styles.monoMuted}>—</span>}
          {/* A login that works at more stores says so (one login,
              more than one store: Auth INVARIANTS "Store members"). */}
          {u.other_store_names.length > 0 && (
            <div className={styles.userMeta}>
              {t("saUsers.alsoAt", { names: u.other_store_names.join(", ") })}
            </div>
          )}
        </div>
      ),
    },
    {
      key: "status", header: t("common.status"),
      render: (u) => (
        <Pill tone={u.is_active ? "accent" : "neutral"}>
          {u.is_active ? t("common.active") : t("common.inactive")}
        </Pill>
      ),
    },
    {
      key: "2fa", header: t("saUsers.col2fa"),
      render: (u) => (u.has_2fa
        ? <Pill tone="success">{t("saUsers.enrolled")}</Pill>
        : <span className={styles.monoMuted}>—</span>),
    },
    {
      key: "last", header: t("saUsers.colLastLogin"),
      render: (u) => (
        <span className={styles.monoMuted}>
          {u.last_login_at ? formatDate(u.last_login_at) : t("saUsers.never")}
        </span>
      ),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (u) => (u.role === "superadmin" ? null : (
        <RowActions
          title={nameOf(u)}
          actions={[
            {
              label: u.is_active ? t("saUsers.disable") : t("saUsers.enable"),
              onClick: () => onAction(u, u.is_active ? "turnOff" : "turnOn"),
              disabled: busyId === u.id,
              perm: "sa_user_active.update",
            },
            {
              label: t("saUsers.titleResetPw"),
              onClick: () => onAction(u, "resetpw"),
              disabled: busyId === u.id,
              perm: "sa_user_password.update",
            },
            ...(u.has_2fa ? [{
              label: t("saUsers.reset2fa"),
              onClick: () => onAction(u, "reset2fa"),
              disabled: busyId === u.id,
              perm: "sa_user_2fa.update",
            }] : []),
            {
              // A turned-off login can't be signed in as (the server
              // refuses it): turn it on first.
              label: t("saUsers.impersonate"),
              hidden: !u.is_active,
              onClick: () => onAction(u, "impersonate"),
              disabled: busyId === u.id,
              perm: "sa_impersonate.update",
            },
            {
              label: t("saUsers.titleRevoke"),
              onClick: () => onAction(u, "revokesessions"),
              disabled: busyId === u.id,
              perm: "sa_user_sessions.update",
            },
          ]}
        />
      )),
    },
  ];
}
