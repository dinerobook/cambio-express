import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  againBody, cancelInvite, sendInvite, type StoreInviteRow,
} from "../api/invites";
import { roleLabel } from "../api/roles";
import { formatDate } from "../lib/datetime";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { useT } from "../i18n";
import {
  Card, ConfirmDialog, DataTable, Pill,
  RowActions, Section, useToast, type DataColumn,
} from "./ui";

// Open invites, under the Employees list: the ones for an email nobody
// on the list has. An invite made for a person is on that person's own
// line and page. Rules: api/Modules/Auth/Services/invites.py.

function roleWords(row: { role: string; role_name: string }): string {
  return row.role === "admin" ? roleLabel("admin") : row.role_name;
}

/** A store's open invites, expired ones included: who, the role,
 *  who sent it, until when, and Invite again / Cancel (under `perm`).
 *  The store's Employees page and the superadmin's store page both
 *  list them with this table. */
export function InviteTable({ rows, busy, perm, onAgain, onCancel }: {
  rows: StoreInviteRow[] | undefined;
  busy: boolean;
  perm: string;
  onAgain: (row: StoreInviteRow) => void;
  onCancel: (row: StoreInviteRow) => void;
}) {
  const t = useT();
  const columns: DataColumn<StoreInviteRow>[] = [
    { key: "email", header: t("common.email"), render: (r) => <strong>{r.email}</strong> },
    { key: "role", header: t("employee.role"), render: (r) => <Pill tone="neutral">{roleWords(r)}</Pill> },
    { key: "by", header: t("invite.sentBy"), render: (r) => r.invited_by_name || "—" },
    {
      key: "status", header: t("common.status"),
      render: (r) => (r.status === "expired"
        ? <Pill tone="neutral">{t("invite.expired")}</Pill>
        : (
          <>
            <Pill tone="warning">{t("invite.pending")}</Pill>{" "}
            <span className="ds-muted">{t("invite.until", { date: formatDate(r.expires_at) })}</span>
          </>
        )),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (r) => (
        <RowActions
          title={r.email}
          actions={[
            { label: t("invite.again"), perm, disabled: busy, onClick: () => onAgain(r) },
            {
              label: t("invite.cancel"), perm, tone: "danger",
              disabled: busy, onClick: () => onCancel(r),
            },
          ]}
        />
      ),
    },
  ];
  return (
    <DataTable
      columns={columns}
      rows={rows}
      rowKey={(r) => r.id}
      emptyTitle={t("invite.listEmpty")}
    />
  );
}

/** `rows`: the invites to list; nothing shows when there are none. */
export function StoreInvites({ rows }: { rows: StoreInviteRow[] }) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const [busy, setBusy] = useState(false);
  const [cancelRow, setCancelRow] = useState<StoreInviteRow | null>(null);

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["admin", "invites"] });
  }

  async function run(job: () => Promise<unknown>, done: string, failed: string) {
    setBusy(true);
    try {
      await job();
      toast({ message: done, tone: "success" });
      refresh();
    } catch (err) {
      toastApiError(err, failed);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {rows.length > 0 && (
        <Section title={t("invite.listTitle")}>
          <Card>
            <InviteTable
              rows={rows}
              busy={busy}
              perm="users.create"
              onAgain={(r) => {
                void run(
                  () => sendInvite(againBody(r)),
                  t("invite.sent", { email: r.email }),
                  t("invite.sendFailed"),
                );
              }}
              onCancel={setCancelRow}
            />
          </Card>
        </Section>
      )}
      <ConfirmDialog
        open={cancelRow != null}
        title={t("invite.cancelTitle")}
        message={t("invite.cancelBody", { email: cancelRow?.email ?? "" })}
        confirmLabel={t("invite.cancel")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => {
          const row = cancelRow;
          setCancelRow(null);
          if (row) {
            void run(() => cancelInvite(row.id), t("invite.cancelled"), t("invite.cancelFailed"));
          }
        }}
        onCancel={() => setCancelRow(null)}
      />
    </>
  );
}
