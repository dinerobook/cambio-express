import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { sendInvite, type RoleChoice } from "../api/invites";
import { apiErrorMessage } from "../lib/api";
import { serverFieldErrors } from "../lib/loginFields";
import { useT } from "../i18n";
import { choiceFromPick, type RolePick } from "../lib/rolePick";
import { RolePickField, StoreRolePicker } from "./StoreRolePicker";
import { Alert, Button, Field, Input, Modal, ModalActions, useToast } from "./ui";

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Where an invite goes when it is not the signed-in store's own:
 *  the superadmin's store page passes the store's roles and its own
 *  send (owner, 2026-12-09). */
export interface InviteTarget {
  roles: { id: number; name: string }[];
  canGiveAdmin: boolean;
  send: (body: { email: string } & RoleChoice) => Promise<{ email: string }>;
  /** The open-invites list to refresh after sending. */
  queryKey: readonly unknown[];
}

/** Invite someone to a store by email, with a role (owner,
 *  2026-12-04: "invite email se hi honga"). Someone who already has a
 *  DineroBook login sees it in their bell and an email and accepts;
 *  anyone else gets an email to make their login. Nobody types a
 *  password. The sender is not told which (the answer is the same).
 *  Without `target` it is the signed-in store's own invite. Mount
 *  only while open. */
export function InviteModal({ onClose, target }: {
  onClose: () => void;
  target?: InviteTarget;
}) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const [email, setEmail] = useState("");
  const [pick, setPick] = useState<RolePick>("");
  const [errors, setErrors] = useState<{ email?: string; role?: string }>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const choice = choiceFromPick(pick);
    const next: { email?: string; role?: string } = {};
    if (!EMAIL.test(email.trim())) next.email = t("loginFields.emailBad");
    if (!choice) next.role = t("userForm.chooseRole");
    setErrors(next);
    if (next.email || next.role || !choice) return;
    setBusy(true);
    setServerError(null);
    try {
      const body = { email: email.trim(), ...choice };
      const row = target ? await target.send(body) : await sendInvite(body);
      toast({ message: t("invite.sent", { email: row.email }), tone: "success" });
      void qc.invalidateQueries({ queryKey: target?.queryKey ?? ["admin", "invites"] });
      onClose();
    } catch (err) {
      const fields = serverFieldErrors(err);
      if (fields && (fields.email || fields.role)) {
        setErrors({ email: fields.email, role: fields.role });
      } else {
        setServerError(apiErrorMessage(err, t("invite.sendFailed")));
      }
    } finally {
      setBusy(false);
    }
  }

  const pickProps = {
    value: pick,
    onChange: (v: RolePick) => {
      setPick(v);
      if (errors.role) setErrors((x) => ({ ...x, role: undefined }));
    },
    disabled: busy,
    error: errors.role,
    hint: t("invite.roleHint"),
  };

  return (
    <Modal open onClose={onClose} title={t("invite.title")} disabled={busy}>
      <form className="ds-form" onSubmit={(e) => { void onSubmit(e); }} noValidate>
        {serverError && <Alert tone="error">{serverError}</Alert>}
        <p style={{ marginTop: 0 }}>{t("invite.lead")}</p>
        <Field
          label={t("loginFields.email")} required error={errors.email}
          hint={t("invite.emailHint")}
        >
          <Input
            type="email" value={email} autoComplete="off" maxLength={255}
            onChange={(e) => {
              setEmail(e.target.value);
              if (errors.email) setErrors((x) => ({ ...x, email: undefined }));
            }}
            disabled={busy}
          />
        </Field>
        {target ? (
          <RolePickField
            {...pickProps}
            roles={target.roles}
            canGiveAdmin={target.canGiveAdmin}
          />
        ) : (
          <StoreRolePicker {...pickProps} />
        )}
        <ModalActions>
          <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy}>
            {t("invite.send")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
