import {
  Checkbox, DateInput, Field, InfoTip, Input, MoneyInput, Section, Select, Switch,
} from "./ui";
import { useT, type MessageKey } from "../i18n";
import {
  draftAddress, recordAddressKey, type EmployeeDraft,
} from "../lib/employeeDraft";
import type { AddressKey } from "../lib/address";
import { AddressFields } from "./AddressFields";
import type { RolePick } from "../lib/rolePick";
import { StoreRolePicker } from "./StoreRolePicker";

// The fields of one employee's HR record, shared by the Add employee
// popup (EmployeeFormModal) and the employee's own page (EmployeeForm,
// Profile and Payroll tabs). One set of labels, limits and options, so
// the two can never drift apart (UI-STANDARDS §6).

// `value` is stored; `label` is a translator key.
const SCHEDULES: { value: string; label: MessageKey }[] = [
  { value: "", label: "employee.scheduleNotSet" },
  { value: "weekly", label: "employee.scheduleWeekly" },
  { value: "biweekly", label: "employee.scheduleBiweekly" },
  { value: "semimonthly", label: "employee.scheduleSemimonthly" },
  { value: "monthly", label: "employee.scheduleMonthly" },
];

type SetField = <K extends keyof EmployeeDraft>(key: K, value: EmployeeDraft[K]) => void;

/** Who the person is: name (required), date of birth, the active
 *  switch (an existing record only), email, phone and address. */
export function EmployeeProfileFields({
  draft, set, busy, nameError, onNameEdit, showActive = false,
  emailError, onEmailEdit, emailRequired = false, emailHint, emailLocked = false,
  addressErrors = {}, onAddressEdit,
}: {
  draft: EmployeeDraft;
  set: SetField;
  busy: boolean;
  /** The inline "name is required" error, when shown. */
  nameError: string | null;
  /** Called as the name is typed, so the caller can clear its error. */
  onNameEdit?: () => void;
  showActive?: boolean;
  /** The email's inline error ("Can sign in" needs one). */
  emailError?: string | null;
  onEmailEdit?: () => void;
  emailRequired?: boolean;
  emailHint?: string;
  /** Shown, not changed: it is their login at another store. */
  emailLocked?: boolean;
  /** The address's inline errors (a state, a ZIP). */
  addressErrors?: Partial<Record<AddressKey, string>>;
  onAddressEdit?: (part: AddressKey) => void;
}) {
  const t = useT();
  return (
    <>
      <Section title={t("employee.basicInfo")}>
        <Field label={t("employee.fullName")} error={nameError} required>
          <Input
            type="text" maxLength={120}
            value={draft.name}
            onChange={(e) => {
              set("name", e.target.value);
              onNameEdit?.();
            }}
            disabled={busy}
          />
        </Field>
        <Field label={t("employee.dob")}>
          <DateInput
            value={draft.date_of_birth}
            onChange={(e) => set("date_of_birth", e.target.value)}
            disabled={busy}
          />
        </Field>
        {showActive && (
          <Checkbox
            checked={draft.is_active}
            onChange={(v) => set("is_active", v)}
            disabled={busy}
          >
            {t("employee.isActive")}
          </Checkbox>
        )}
      </Section>

      <Section title={t("employee.contact")}>
        <Field
          label={t("common.email")} required={emailRequired}
          error={emailError ?? undefined} hint={emailHint}
        >
          <Input
            type="email" maxLength={255}
            value={draft.email}
            onChange={(e) => {
              set("email", e.target.value);
              onEmailEdit?.();
            }}
            disabled={busy || emailLocked}
          />
        </Field>
        <Field label={t("common.phone")}>
          <Input
            type="tel" maxLength={40}
            value={draft.phone}
            onChange={(e) => set("phone", e.target.value)}
            disabled={busy}
          />
        </Field>
        {/* The US address, the same block as a login's (owner,
            2026-12-09: "jo usa mein standard ha ... user mein ushi ko
            follow karona"). */}
        <AddressFields
          value={draftAddress(draft)}
          onChange={(next, part) => {
            set(recordAddressKey(part), next[part]);
            onAddressEdit?.(part);
          }}
          errors={addressErrors}
          disabled={busy}
          hint={t("loginFields.optional")}
        />
      </Section>
    </>
  );
}

/** In payroll or not, and only then what the person costs: hourly
 *  rate, hire date and pay schedule (owner, 2026-12-28). Switched off,
 *  the boxes go and what was typed in them is kept. */
export function EmployeePayrollFields({
  draft, set, busy,
}: {
  draft: EmployeeDraft;
  set: SetField;
  busy: boolean;
}) {
  const t = useT();
  return (
    <Section title={t("employee.tabPayroll")}>
      <div>
        <Switch
          checked={draft.payroll_enabled}
          onChange={(on) => set("payroll_enabled", on)}
          disabled={busy}
        >
          {t("employee.onPayroll")}
        </Switch>{" "}
        <InfoTip text={t("employee.onPayrollTip")} />
      </div>
      {draft.payroll_enabled ? (
        <>
          <MoneyInput
            label={t("employee.hourlyRate")}
            hint={t("employee.hourlyRateHint")}
            value={draft.hourly_rate}
            onChange={(next) => set("hourly_rate", next)}
            disabled={busy}
          />
          <Field label={t("employee.hiredOn")}>
            <DateInput
              value={draft.hired_on}
              onChange={(e) => set("hired_on", e.target.value)}
              disabled={busy}
            />
          </Field>
          <Field label={t("employee.payrollSchedule")}>
            <Select
              value={draft.payroll_schedule}
              onChange={(e) => set("payroll_schedule", e.target.value)}
              disabled={busy}
            >
              {SCHEDULES.map((s) => (
                <option key={s.value} value={s.value}>{t(s.label)}</option>
              ))}
            </Select>
          </Field>
        </>
      ) : (
        <p className="ds-muted" style={{ margin: 0 }}>{t("employee.payrollOffNote")}</p>
      )}
    </Section>
  );
}


/** "Can sign in" (owner, 2026-12-09: one person, one record): ticked,
 *  the person gets an invitation at their email with the role picked
 *  here, and sets their own password. Nobody types a password for
 *  them. Unticked, they are a record only (the time clock, payroll,
 *  "Processed by"), and can be invited later from their page. */
export function EmployeeSignInFields({
  on, setOn, pick, setPick, roleError, busy,
}: {
  on: boolean;
  setOn: (next: boolean) => void;
  pick: RolePick;
  setPick: (next: RolePick) => void;
  roleError?: string | null;
  busy: boolean;
}) {
  const t = useT();
  return (
    <Section title={t("employee.login")}>
      <Checkbox checked={on} onChange={setOn} disabled={busy}>
        {t("employee.canSignIn")}
      </Checkbox>
      {on && (
        <StoreRolePicker
          value={pick}
          onChange={setPick}
          disabled={busy}
          error={roleError}
          hint={t("employee.canSignInHint")}
        />
      )}
    </Section>
  );
}
