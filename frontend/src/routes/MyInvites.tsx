import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import {
  acceptInvite, declineInvite, useMyInvites,
  type InviteAccepted, type MyInviteRow,
} from "../api/invites";
import { roleLabel } from "../api/roles";
import { switchStore } from "../api/switchStore";
import { homePathFor } from "../lib/access";
import { formatDate } from "../lib/datetime";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { PageCrumbs } from "../components/PageCrumbs";
import {
  Alert, Button, Card, DataTable, PageHeader, PageShell, Pill, RowActions,
  useToast, type DataColumn,
} from "../components/ui";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// /app/invites — other stores' invites to the signed-in person (owner,
// 2026-12-04: "agar already existing user ha toh bell AUR link dono
// jaye"). The bell item opens this page; the email's link opens
// /join, which accepts with its token (JoinStore). Only invites made
// to this login show here (Auth INVARIANTS "Store invites").
// Accepting adds the store to the person's list (top-bar store switch);
// their own store and this session stay as they are.

export default function MyInvites() {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const navigate = useNavigate();
  const { data, isLoading, isError, error, refetch } = useMyInvites();
  const [busy, setBusy] = useState(false);
  const [joined, setJoined] = useState<InviteAccepted | null>(null);

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["me", "invites"] });
    void qc.invalidateQueries({ queryKey: ["auth", "my-stores"] });
    void qc.invalidateQueries({ queryKey: ["notifications", "bell"] });
  }

  async function accept(row: MyInviteRow) {
    setBusy(true);
    try {
      const done = await acceptInvite(row.id);
      setJoined(done);
      toast({ message: t("myInvites.joined", { store: done.store_name }), tone: "success" });
      refresh();
    } catch (err) {
      toastApiError(err, t("myInvites.acceptFailed"));
      refresh();
    } finally {
      setBusy(false);
    }
  }

  async function decline(row: MyInviteRow) {
    setBusy(true);
    try {
      await declineInvite(row.id);
      toast({ message: t("myInvites.declined", { store: row.store_name }), tone: "success" });
      refresh();
    } catch (err) {
      toastApiError(err, t("myInvites.declineFailed"));
      refresh();
    } finally {
      setBusy(false);
    }
  }

  async function open(storeId: number) {
    setBusy(true);
    try {
      const result = await switchStore(storeId);
      qc.clear(); // every cached query belonged to the old store
      navigate(homePathFor({ role: result.role, permissions: result.permissions }));
    } catch (err) {
      toastApiError(err, t("switchStore.couldNotSwitch"));
    } finally {
      setBusy(false);
    }
  }

  const columns: DataColumn<MyInviteRow>[] = [
    { key: "store", header: t("myInvites.store"), render: (r) => <strong>{r.store_name}</strong> },
    {
      key: "role", header: t("employee.role"),
      render: (r) => (
        <Pill tone="neutral">{r.role === "admin" ? roleLabel("admin") : r.role_name}</Pill>
      ),
    },
    { key: "from", header: t("myInvites.from"), render: (r) => r.invited_by_name || "—" },
    {
      key: "until", header: t("myInvites.until"),
      render: (r) => formatDate(r.expires_at),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (r) => (
        <RowActions
          title={r.store_name}
          actions={[
            { label: t("myInvites.accept"), tone: "primary", disabled: busy, onClick: () => { void accept(r); } },
            { label: t("myInvites.decline"), disabled: busy, onClick: () => { void decline(r); } },
          ]}
        />
      ),
    },
  ];

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader title={navWord("Invites")} subtitle={t("myInvites.subtitle")} />
      {joined && (
        <Alert tone="success">
          {t("myInvites.joinedBody", { store: joined.store_name })}{" "}
          <Button size="sm" tone="secondary" disabled={busy} onClick={() => { void open(joined.store_id); }}>
            {t("myInvites.open", { store: joined.store_name })}
          </Button>
        </Alert>
      )}
      <Card>
        <DataTable
          columns={columns}
          rows={data?.rows}
          rowKey={(r) => r.id}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          emptyTitle={t("myInvites.emptyTitle")}
          emptyBody={t("myInvites.emptyBody")}
        />
      </Card>
    </PageShell>
  );
}
