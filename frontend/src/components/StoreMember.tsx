import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import type { EmployeeLoginInfo, EmployeeRow } from "../api/employees";
import { changeMemberRole, removeMember } from "../api/invites";
import { apiErrorMessage } from "../lib/api";
import { choiceFromPick, pickFromChoice, type RolePick } from "../lib/rolePick";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { useT } from "../i18n";
import { StoreRolePicker } from "./StoreRolePicker";
import { Alert, Button, ConfirmDialog, Modal, ModalActions, useToast } from "./ui";

// Somebody from another store who works here too: their login and their
// own store are theirs, this store only says their role here and takes
// them off. Both jobs are on their row (Employees) and on their page
// (Login & access). Rules: api/Modules/Auth/Services/members.py.

export type MemberJob = { kind: "role" | "remove"; person: EmployeeRow };

export function MemberJobDialog({ job, onClose, onDone }: {
  job: MemberJob | null;
  onClose: () => void;
  onDone?: (job: MemberJob) => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const [busy, setBusy] = useState(false);

  function done(message: string) {
    toast({ message, tone: "success" });
    void qc.invalidateQueries({ queryKey: ["employees"] });
    void qc.invalidateQueries({ queryKey: ["admin", "roles"] });
    if (job) onDone?.(job);
    onClose();
  }

  async function remove() {
    if (!job?.person.login) return;
    setBusy(true);
    try {
      await removeMember(job.person.login.user_id);
      done(t("invite.removed", { name: job.person.name }));
    } catch (err) {
      toastApiError(err, t("invite.removeFailed"));
      onClose();
    } finally {
      setBusy(false);
    }
  }

  if (job?.kind === "role" && job.person.login) {
    return (
      <MemberRoleModal
        name={job.person.name}
        login={job.person.login}
        onClose={onClose}
        onSaved={() => done(t("invite.roleChanged", { name: job.person.name }))}
      />
    );
  }
  return (
    <ConfirmDialog
      open={job?.kind === "remove"}
      title={t("invite.removeTitle")}
      message={t("invite.removeBody", { name: job?.person.name ?? "" })}
      confirmLabel={t("invite.removeHere")}
      confirmTone="danger"
      busy={busy}
      onConfirm={() => { void remove(); }}
      onCancel={onClose}
    />
  );
}

/** Change what they hold here. Their session here starts over. */
function MemberRoleModal({ name, login, onClose, onSaved }: {
  name: string;
  login: EmployeeLoginInfo;
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useT();
  const [pick, setPick] = useState<RolePick>(pickFromChoice({
    role: login.role === "admin" ? "admin" : "employee",
    store_role_id: login.store_role_id,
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
      await changeMemberRole(login.user_id, choice);
      onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("invite.changeFailed")));
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} disabled={busy} title={t("invite.changeTitle", { name })}>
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
