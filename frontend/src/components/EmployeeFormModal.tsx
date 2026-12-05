import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { createEmployee, type EmployeeCreateBody } from "../api/employees";
import { apiErrorMessage } from "../lib/api";
import { Alert, Button, Modal, ModalActions, useToast } from "./ui";
import { EmployeePayrollFields, EmployeeProfileFields } from "./EmployeeFields";
import { BLANK_EMPLOYEE, type EmployeeDraft } from "../lib/employeeDraft";
import { useT } from "../i18n";

// Add employee is a popup on the Employees list (owner, 2026-12-04:
// "clicking Add Employee opens a modal on the current page rather
// than navigating to /app/employees/new"; UI-STANDARDS "Popup or
// page"). Profile and Payroll in one form; the person's login is added
// later from their own page, which needs the record to exist first.
//
// Mount it only while open: each open starts from a blank form.

export function EmployeeFormModal({ onClose }: { onClose: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const [draft, setDraft] = useState<EmployeeDraft>(BLANK_EMPLOYEE);
  const [busy, setBusy] = useState(false);
  const [nameError, setNameError] = useState<string | null>(null);
  const [serverError, setServerError] = useState<string | null>(null);

  function set<K extends keyof EmployeeDraft>(key: K, value: EmployeeDraft[K]) {
    setDraft((d) => ({ ...d, [key]: value }));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!draft.name.trim()) {
      setNameError(t("employee.nameRequired"));
      return;
    }
    setNameError(null);
    setBusy(true);
    setServerError(null);
    try {
      const body: EmployeeCreateBody = {
        name: draft.name.trim(),
        hourly_rate: draft.hourly_rate,
        email: draft.email,
        phone: draft.phone,
        address_line1: draft.address_line1,
        address_line2: draft.address_line2,
        payroll_schedule: draft.payroll_schedule,
      };
      if (draft.hired_on) body.hired_on = draft.hired_on;
      if (draft.date_of_birth) body.date_of_birth = draft.date_of_birth;
      await createEmployee(body);
      toast({ message: t("employee.created"), tone: "success" });
      void qc.invalidateQueries({ queryKey: ["employees"] });
      onClose();
    } catch (err) {
      setServerError(apiErrorMessage(err, t("employee.saveFailed")));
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
        />
        <EmployeePayrollFields draft={draft} set={set} busy={busy} />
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
