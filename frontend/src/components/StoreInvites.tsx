import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  cancelInvite, changeMemberRole, removeMember, sendInvite,
  useStoreInvites, useStoreMembers,
  againBody, type StoreInviteRow, type StoreMemberRow,
} from "../api/invites";
import { roleLabel } from "../api/roles";
import { apiErrorMessage } from "../lib/api";
import { formatDate } from "../lib/datetime";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { useT } from "../i18n";
import { choiceFromPick, pickFromChoice, type RolePick } from "../lib/rolePick";
import { StoreRolePicker } from "./StoreRolePicker";
import {
  Alert, Button, Card, ConfirmDialog, DataTable, Modal, ModalActions, Pill,
  RowActions, Section, useToast, type DataColumn,
} from "./ui";

// The store's open invites and the people from other stores who work
// here (an accepted invite), under the Employees list. Each section
// shows only when it has rows. Rules: api/Modules/Auth/Services/invites.py.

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

export function StoreInvites() {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const invites = useStoreInvites();
  const members = useStoreMembers();
  const [busy, setBusy] = useState(false);
  const [cancelRow, setCancelRow] = useState<StoreInviteRow | null>(null);
  const [removeRow, setRemoveRow] = useState<StoreMemberRow | null>(null);
  const [changeRow, setChangeRow] = useState<StoreMemberRow | null>(null);

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["admin", "invites"] });
    void qc.invalidateQueries({ queryKey: ["admin", "members"] });
    void qc.invalidateQueries({ queryKey: ["admin", "roles"] });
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

  const memberColumns: DataColumn<StoreMemberRow>[] = [
    { key: "name", header: t("common.name"), render: (r) => <strong>{r.name}</strong> },
    { key: "email", header: t("common.email"), render: (r) => r.email || "—" },
    {
      key: "role", header: t("employee.role"),
      render: (r) => (
        <Pill tone={r.role === "admin" ? "accent" : "neutral"}>{roleWords(r)}</Pill>
      ),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (r) => (
        <RowActions
          title={r.name}
          actions={[
            {
              label: t("invite.changeRole"), perm: "users.update",
              hidden: !r.can_manage || r.is_last_admin, disabled: busy,
              onClick: () => setChangeRow(r),
            },
            {
              label: t("invite.removeHere"), perm: "users.update", tone: "danger",
              hidden: !r.can_manage || r.is_last_admin, disabled: busy,
              onClick: () => setRemoveRow(r),
            },
          ]}
        />
      ),
    },
  ];

  const inviteRows = invites.data?.rows ?? [];
  const memberRows = members.data?.rows ?? [];

  return (
    <>
      {inviteRows.length > 0 && (
        <Section title={t("invite.listTitle")}>
          <Card>
            <InviteTable
              rows={inviteRows}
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
      {memberRows.length > 0 && (
        <Section title={t("invite.membersTitle")}>
          <Card>
            <p style={{ marginTop: 0 }}>{t("invite.membersBody")}</p>
            <DataTable
              columns={memberColumns}
              rows={memberRows}
              rowKey={(r) => r.user_id}
              emptyTitle={t("invite.membersTitle")}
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
      <ConfirmDialog
        open={removeRow != null}
        title={t("invite.removeTitle")}
        message={t("invite.removeBody", { name: removeRow?.name ?? "" })}
        confirmLabel={t("invite.removeHere")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => {
          const row = removeRow;
          setRemoveRow(null);
          if (row) {
            void run(
              () => removeMember(row.user_id),
              t("invite.removed", { name: row.name }),
              t("invite.removeFailed"),
            );
          }
        }}
        onCancel={() => setRemoveRow(null)}
      />
      {changeRow && (
        <MemberRoleModal
          row={changeRow}
          onClose={() => setChangeRow(null)}
          onSaved={() => {
            setChangeRow(null);
            refresh();
          }}
        />
      )}
    </>
  );
}

/** Change what someone from another store holds here. Their own
 *  store is untouched; their session here starts over. */
function MemberRoleModal({
  row, onClose, onSaved,
}: { row: StoreMemberRow; onClose: () => void; onSaved: () => void }) {
  const t = useT();
  const toast = useToast();
  const [pick, setPick] = useState<RolePick>(pickFromChoice({
    role: row.role === "admin" ? "admin" : "employee",
    store_role_id: row.store_role_id ?? null,
  }));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save() {
    const choice = choiceFromPick(pick);
    if (!choice) {
      setError(t("userForm.chooseRole"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await changeMemberRole(row.user_id, choice);
      toast({ message: t("invite.roleChanged", { name: row.name }), tone: "success" });
      onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("invite.changeFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} disabled={busy} title={t("invite.changeTitle", { name: row.name })}>
      {error && <Alert tone="error">{error}</Alert>}
      <StoreRolePicker value={pick} onChange={setPick} disabled={busy} />
      <ModalActions>
        <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
          {t("common.cancel")}
        </Button>
        <Button type="button" busy={busy} disabled={busy} onClick={() => { void save(); }}>
          {t("common.save")}
        </Button>
      </ModalActions>
    </Modal>
  );
}
