import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { createEmployee, type EmployeeCreateBody } from "../api/employees";
import { sendInvite } from "../api/invites";
import { ApiError, apiErrorMessage } from "../lib/api";
import { looksLikeEmail, serverFieldErrors } from "../lib/loginFields";
import { canDo } from "../lib/access";
import { choiceFromPick, type RolePick } from "../lib/rolePick";
import { Alert, Button, Modal, ModalActions, useToast } from "./ui";
import {
  EmployeePayrollFields, EmployeeProfileFields, EmployeeSignInFields,
} from "./EmployeeFields";
import {
  BLANK_EMPLOYEE, draftAddressBody, draftAddressErrors, type EmployeeDraft,
} from "../lib/employeeDraft";
import type { AddressKey } from "../lib/address";
import { useT } from "../i18n";


// Add employee is a popup on the Employees list (owner, 2026-12-04:
// "clicking Add Employee opens a modal on the current page rather
// than navigating to /app/employees/new"; UI-STANDARDS "Popup or
// page"). ONE form for the person (owner, 2026-12-09: "User aur
// employee dono ek hi ha"): Profile, Payroll and "Can sign in". Ticked,
// the record is made and an invitation goes to their email with the
// role, for that record: the login it makes IS this person.
//
// A person is on the list once (owner, 2026-12-28): the email of
// somebody already here opens their page instead of making a second.
//
// Mount it only while open: each open starts from a blank form.

/** Who the server says has this email already, or null. */
function personAlreadyHere(err: unknown): number | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  const detail = (err.body as { detail?: { employee_id?: unknown } } | null)?.detail;
  return typeof detail?.employee_id === "number" ? detail.employee_id : null;
}

export function EmployeeFormModal({ onClose }: { onClose: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const [draft, setDraft] = useState<EmployeeDraft>(BLANK_EMPLOYEE);
  const [busy, setBusy] = useState(false);
  const [nameError, setNameError] = useState<string | null>(null);
  const [serverError, setServerError] = useState<string | null>(null);
  // Inviting needs Users Add, like the Invite button.
  const mayInvite = canDo("users.create");
  const [signIn, setSignIn] = useState(false);
  const [pick, setPick] = useState<RolePick>("");
  const [emailError, setEmailError] = useState<string | null>(null);
  const [roleError, setRoleError] = useState<string | null>(null);
  const [addressErrors, setAddressErrors] = useState<Partial<Record<AddressKey, string>>>({});

  function set<K extends keyof EmployeeDraft>(key: K, value: EmployeeDraft[K]) {
    setDraft((d) => ({ ...d, [key]: value }));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const choice = signIn ? choiceFromPick(pick) : null;
    const badName = !draft.name.trim();
    const badEmail = signIn && !looksLikeEmail(draft.email);
    const badRole = signIn && choice == null;
    setNameError(badName ? t("employee.nameRequired") : null);
    setEmailError(badEmail ? t("employee.emailForInvite") : null);
    setRoleError(badRole ? t("userForm.chooseRole") : null);
    const badAddress = draftAddressErrors(draft);
    setAddressErrors(badAddress);
    if (badName || badEmail || badRole || Object.keys(badAddress).length) return;
    setBusy(true);
    setServerError(null);
    try {
      const body: EmployeeCreateBody = {
        name: draft.name.trim(),
        hourly_rate: draft.hourly_rate,
        email: draft.email,
        phone: draft.phone,
        ...draftAddressBody(draft),
        payroll_schedule: draft.payroll_schedule,
        payroll_enabled: draft.payroll_enabled,
      };
      if (draft.hired_on) body.hired_on = draft.hired_on;
      if (draft.date_of_birth) body.date_of_birth = draft.date_of_birth;
      const made = await createEmployee(body);
      void qc.invalidateQueries({ queryKey: ["employees"] });
      if (signIn && choice) {
        const email = draft.email.trim();
        try {
          await sendInvite({ email, ...choice, store_employee_id: made.id });
          toast({
            message: t("employee.createdInvited", { name: made.name, email }),
            tone: "success",
          });
        } catch (err) {
          // The record stands; the invite can be sent from their page.
          toast({
            message: t("employee.inviteNotSent", {
              name: made.name, reason: apiErrorMessage(err, t("invite.sendFailed")),
            }),
            tone: "error",
          });
        }
        void qc.invalidateQueries({ queryKey: ["admin", "invites"] });
      } else {
        toast({ message: t("employee.created"), tone: "success" });
      }
      onClose();
    } catch (err) {
      const reason = apiErrorMessage(err, t("employee.saveFailed"));
      const person = personAlreadyHere(err);
      if (person != null && canDo("users.update")) {
        toast({ message: t("employee.openedInstead", { reason }), tone: "info" });
        void qc.invalidateQueries({ queryKey: ["employees"] });
        onClose();
        navigate(`/employees/${person}/edit${signIn ? "?tab=login" : ""}`);
        return;
      }
      const badMail = serverFieldErrors(err)?.email;
      if (badMail) setEmailError(badMail);
      else setServerError(reason);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose} title={t("employee.addTitle")} size="lg"
      disabled={busy}
    >
      <form className="ds-form" onSubmit={(e) => { void onSubmit(e); }}>
        {serverError && <Alert tone="error">{serverError}</Alert>}
        <EmployeeProfileFields
          draft={draft} set={set} busy={busy}
          nameError={nameError}
          onNameEdit={() => { if (nameError) setNameError(null); }}
          emailError={emailError}
          onEmailEdit={() => { if (emailError) setEmailError(null); }}
          emailRequired={signIn}
          emailHint={signIn ? t("employee.emailInviteHint") : undefined}
          addressErrors={addressErrors}
          onAddressEdit={(part) => {
            if (addressErrors[part]) setAddressErrors((e) => ({ ...e, [part]: undefined }));
          }}
        />
        <EmployeePayrollFields draft={draft} set={set} busy={busy} />
        {mayInvite && (
          <EmployeeSignInFields
            on={signIn}
            setOn={(v) => {
              setSignIn(v);
              if (!v) { setEmailError(null); setRoleError(null); }
            }}
            pick={pick}
            setPick={(v) => { setPick(v); if (roleError) setRoleError(null); }}
            roleError={roleError}
            busy={busy}
          />
        )}
        <ModalActions>
          <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy}>
            {busy ? t("common.saving") : t("employee.create")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
