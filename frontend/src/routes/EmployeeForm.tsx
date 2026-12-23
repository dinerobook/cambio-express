import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  linkEmployeeLogin, unlinkEmployeeLogin, updateEmployee, useEmployees,
  type EmployeeUpdateBody,
} from "../api/employees";
import {
  againBody, cancelInvite, sendInvite, useStoreInvites, type StoreInviteRow,
} from "../api/invites";
import { canDo } from "../lib/access";
import { updateAdminUser } from "../api/admin";
import { MIN_PASSWORD } from "../lib/loginFields";
import { choiceFromPick, type RolePick } from "../lib/rolePick";
import { StoreRolePicker } from "../components/StoreRolePicker";
import { LoginAccessForm } from "../components/LoginAccessForm";
import { InviteTable } from "../components/StoreInvites";
import { apiErrorMessage } from "../lib/api";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { accountTypeLabel } from "../lib/permissions";
import {
  InfoTip,
  Alert, Button, Card, ConfirmDialog, ErrorState, Field,
  FormActions, Modal, PageHeader, PageShell, PageSkeleton, PasswordInput,
  Pill, Section, Select, TabsBar, TabsButton, useToast,
} from "../components/ui";
import {
  EmployeePayrollFields, EmployeeProfileFields,
} from "../components/EmployeeFields";
import {
  BLANK_EMPLOYEE, draftAddressBody, draftAddressErrors, type EmployeeDraft,
} from "../lib/employeeDraft";
import type { AddressKey } from "../lib/address";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import {
  resolveEmployeeTab, visibleEmployeeTabs, type EmployeeTabKey,
} from "./employeeFormTabs";
import styles from "./EmployeeForm.module.css";
import { PageCrumbs } from "../components/PageCrumbs";
import { useT } from "../i18n";

// /app/employees/:id/edit — the person's own page in the unified
// Employees hub (E-2). Adding someone is the Add employee popup on the
// list (EmployeeFormModal, owner 2026-12-04); both render the same
// fields (components/EmployeeFields.tsx). Split across tabs (E-3) so
// one person's record doesn't read as one endless form: Profile
// (who they are), Payroll (what they cost), Login & access (how
// they sign in). A person with a login gets its role and access in a
// popup the moment the Login & access tab opens (owner, 2026-12-10:
// "direct popup show hona", Unlink on it too): the shared
// LoginAccessForm, also behind the old /admin/users/:uid/edit page.
//
// The tab lives in `?tab=` rather than component state so the
// Employees list can deep-link straight at a person's access
// ("Manage access" row action) and the back button steps through
// tabs. All tabs share ONE form and ONE Save — switching tabs
// never discards typing.
//
// One person, one record (owner, 2026-12-09): the name, email, phone
// and address here are the person's login's too (the server keeps the
// two in step). Someone with no sign-in gets one by invitation only:
// the role picked on the Sign-in tab and an email to their address,
// for this record; nobody types a password for them.
//
// The tab list + `?tab=` resolution rules live in
// ./employeeFormTabs.ts so they can be unit-tested on their own.

export default function EmployeeForm() {
  const { id: idStr } = useParams();
  // Edit only: Add is the popup on the list.
  const empId = Number(idStr);

  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const list = useEmployees();
  const t = useT();

  const existing = useMemo(
    () => list.data?.rows.find((r) => r.id === empId) ?? null,
    [list.data, empId],
  );
  const loginOnly = list.data?.login_only ?? [];

  const [draft, setDraft] = useState<EmployeeDraft>(BLANK_EMPLOYEE);
  const [baseline, setBaseline] = useState<EmployeeDraft>(BLANK_EMPLOYEE);
  const [busy, setBusy] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const [linkPick, setLinkPick] = useState<string>("");
  const [confirmUnlink, setConfirmUnlink] = useState(false);
  const [nameError, setNameError] = useState<string | null>(null);
  const [addressErrors, setAddressErrors] = useState<Partial<Record<AddressKey, string>>>({});
  // Sign-in by invitation (owner, 2026-12-09).
  const invites = useStoreInvites();
  const [pick, setPick] = useState<RolePick>("");
  const [roleError, setRoleError] = useState<string | null>(null);
  const [cancelRow, setCancelRow] = useState<StoreInviteRow | null>(null);
  const waiting = (invites.data?.rows ?? []).filter((r) => r.store_employee_id === empId);

  const [searchParams, setSearchParams] = useSearchParams();
  const tab = resolveEmployeeTab(searchParams.get("tab"), true);

  // The access popup opens whenever the Login & access tab does
  // (a click, or "Manage access" on the list): closing it only hides
  // it until the tab, or its Edit button, is picked again.
  const [accessClosed, setAccessClosed] = useState(false);

  function goTab(next: EmployeeTabKey) {
    const p = new URLSearchParams(searchParams);
    if (next === "profile") p.delete("tab");
    else p.set("tab", next);
    setSearchParams(p, { replace: true });
    if (next === "login") setAccessClosed(false);
  }

  useEffect(() => {
    if (!existing) return;
    const hydrated: EmployeeDraft = {
      name: existing.name,
      is_active: existing.is_active,
      hourly_rate: existing.hourly_rate,
      hired_on: existing.hired_on ?? "",
      date_of_birth: existing.date_of_birth ?? "",
      email: existing.email,
      phone: existing.phone,
      address_line1: existing.address_line1,
      address_line2: existing.address_line2,
      city: existing.city,
      state: existing.state,
      zip_code: existing.zip_code,
      payroll_schedule: existing.payroll_schedule,
    };
    // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate local editable draft + dirty baseline from the fetched employee row
    setDraft(hydrated);
    setBaseline(hydrated);
  }, [existing]);

  // A new password for the person's login, on the Profile card
  // (owner, 2026-12-09); blank keeps theirs.
  const [password, setPassword] = useState("");
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const canSetPassword = existing?.login != null
    && existing.login.can_manage !== false && canDo("users.update");
  const isDirty = JSON.stringify(draft) !== JSON.stringify(baseline) || password !== "";
  const guard = useUnsavedGuard(isDirty && !busy, {
    message: t("employee.unsavedMessage"),
  });

  function set<K extends keyof EmployeeDraft>(key: K, value: EmployeeDraft[K]) {
    setDraft((d) => ({ ...d, [key]: value }));
  }

  function refresh() {
    void qc.invalidateQueries({ queryKey: ["employees"] });
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    // Validate in JS rather than leaning on `required`: a required
    // input inside a hidden tab panel makes the browser refuse to
    // submit with an error message it can't display ("not
    // focusable"), which reads as a dead Save button. Instead we
    // surface the error and switch to the tab that owns it.
    if (!draft.name.trim()) {
      setNameError(t("employee.nameRequired"));
      goTab("profile");
      return;
    }
    setNameError(null);
    if (password && password.length < MIN_PASSWORD) {
      setPasswordError(t("employee.passwordShort", { n: String(MIN_PASSWORD) }));
      goTab("profile");
      return;
    }
    setPasswordError(null);
    const badAddress = draftAddressErrors(draft);
    setAddressErrors(badAddress);
    if (Object.keys(badAddress).length) {
      goTab("profile");
      return;
    }
    setBusy(true);
    setServerError(null);
    try {
      const body: EmployeeUpdateBody = {
        name: draft.name,
        is_active: draft.is_active,
        hourly_rate: draft.hourly_rate,
        email: draft.email,
        phone: draft.phone,
        ...draftAddressBody(draft),
        payroll_schedule: draft.payroll_schedule,
      };
      if (draft.hired_on) body.hired_on = draft.hired_on;
      else body.clear_hired_on = true;
      if (draft.date_of_birth) body.date_of_birth = draft.date_of_birth;
      else body.clear_date_of_birth = true;
      await updateEmployee(empId, body);
      if (password && existing?.login) {
        await updateAdminUser(existing.login.user_id, { password });
        setPassword("");
      }
      toast({ message: t("employee.updated"), tone: "success" });
      refresh();
      guard.proceed(() => navigate("/employees"));
    } catch (err) {
      setServerError(
        apiErrorMessage(err, t("employee.saveFailed")),
      );
    } finally {
      setBusy(false);
    }
  }

  async function onLink() {
    if (!linkPick) return;
    setBusy(true);
    try {
      await linkEmployeeLogin(empId, Number(linkPick));
      toast({ message: t("employee.loginLinked"), tone: "success" });
      setLinkPick("");
      refresh();
    } catch (err) {
      toastApiError(err, t("employee.linkFailed"));
    } finally {
      setBusy(false);
    }
  }

  function refreshInvites() {
    void qc.invalidateQueries({ queryKey: ["admin", "invites"] });
  }

  async function onInvite() {
    const choice = choiceFromPick(pick);
    if (!choice) {
      setRoleError(t("userForm.chooseRole"));
      return;
    }
    if (!existing?.email) return;
    setBusy(true);
    try {
      await sendInvite({ email: existing.email, ...choice, store_employee_id: empId });
      toast({ message: t("invite.sent", { email: existing.email }), tone: "success" });
      setPick("");
      refreshInvites();
    } catch (err) {
      toastApiError(err, t("invite.sendFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function onInviteAgain(row: StoreInviteRow) {
    setBusy(true);
    try {
      await sendInvite(againBody(row));
      toast({ message: t("invite.sent", { email: row.email }), tone: "success" });
      refreshInvites();
    } catch (err) {
      toastApiError(err, t("invite.sendFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function onCancelInvite(row: StoreInviteRow) {
    setBusy(true);
    try {
      await cancelInvite(row.id);
      toast({ message: t("invite.cancelled"), tone: "success" });
      refreshInvites();
    } catch (err) {
      toastApiError(err, t("invite.cancelFailed"));
    } finally {
      setBusy(false);
      setCancelRow(null);
    }
  }

  async function onUnlink() {
    setBusy(true);
    try {
      await unlinkEmployeeLogin(empId);
      toast({ message: t("employee.loginUnlinked"), tone: "success" });
      setAccessClosed(true);
      refresh();
    } catch (err) {
      toastApiError(err, t("employee.unlinkFailed"));
    } finally {
      setBusy(false);
      setConfirmUnlink(false);
    }
  }

  if (list.isLoading) {
    return (
      <PageShell maxWidth="44rem">
        <PageHeader title={t("employee.editTitle")} />
        <PageSkeleton header={false} />
      </PageShell>
    );
  }
  if (list.isError || (list.data && !existing)) {
    return (
      <PageShell maxWidth="44rem">
        <PageHeader title={t("employee.editTitle")} />
        <ErrorState
          message={t("employee.loadFailed")}
          onRetry={() => { void list.refetch(); }}
        />
      </PageShell>
    );
  }

  return (
    <PageShell maxWidth="44rem">
      <PageCrumbs current={t("employee.editTitle")} />
      <PageHeader title={t("employee.editTitle")} />

      {serverError && <Alert tone="error">{serverError}</Alert>}

      <TabsBar>
        {visibleEmployeeTabs(true).map((tb) => (
          <TabsButton
            key={tb.key}
            active={tab === tb.key}
            onClick={() => goTab(tb.key)}
          >
            {t(tb.label)}
          </TabsButton>
        ))}
      </TabsBar>

      <form onSubmit={onSubmit} className="ds-form">
        {tab === "profile" && (
          <Card>
            <EmployeeProfileFields
              draft={draft} set={set} busy={busy}
              nameError={nameError}
              onNameEdit={() => { if (nameError) setNameError(null); }}
              addressErrors={addressErrors}
              onAddressEdit={(part) => {
                if (addressErrors[part]) setAddressErrors((e) => ({ ...e, [part]: undefined }));
              }}
              showActive
            />
            {canSetPassword && (
              <Field
                label={t("employee.newPassword")}
                error={passwordError ?? undefined}
                hint={t("employee.newPasswordHint", { n: String(MIN_PASSWORD) })}
              >
                <PasswordInput
                  autoComplete="new-password" maxLength={128}
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (passwordError) setPasswordError(null);
                  }}
                  disabled={busy}
                />
              </Field>
            )}
          </Card>
        )}

        {tab === "payroll" && (
          <Card>
            <EmployeePayrollFields draft={draft} set={set} busy={busy} />
          </Card>
        )}

        {tab === "login" && (
          <Card>
            <Section title={t("employee.login")}>
              {existing?.login ? (
                <div className={styles.stack}>
                  <div>
                    <strong>{existing.login.username}</strong>{" "}
                    <Pill tone={existing.login.role === "employee" ? "neutral" : "accent"}>
                      {accountTypeLabel(existing.login.role)}
                    </Pill>{" "}
                    <Pill tone={existing.login.is_active ? "accent" : "neutral"}>
                      {existing.login.is_active ? t("common.active") : t("common.inactive")}
                    </Pill>
                    {existing.login.has_custom_permissions && (
                      <>
                        {" "}
                        <Pill tone="neutral">{t("employee.customAccess")}</Pill>
                      </>
                    )}
                  </div>
                  <div className={styles.actionRow}>
                    {/* Rank rule: an account above the viewer's
                        own (the owner's) is shown, not edited. */}
                    {existing.login.can_manage !== false && (
                      <Button
                        type="button" tone="secondary" size="sm"
                        perm="users.update"
                        onClick={() => setAccessClosed(false)}
                      >
                        {t("employee.editLogin")}
                      </Button>
                    )}
                    <Button
                      type="button" tone="secondary" size="sm"
                      onClick={() => setConfirmUnlink(true)}
                      disabled={busy}
                    >
                      {t("employee.unlinkLogin")}
                    </Button>
                  </div>
                </div>
              ) : (
                <div className={styles.stack}>
                  <p className={styles.note}>
                    {t("employee.noLoginNote")}
                    <InfoTip text={t("employee.noLoginTip")} />
                  </p>
                  {waiting.length > 0 ? (
                    <div className={styles.stack}>
                      <p className={styles.note}>{t("employee.inviteWaiting")}</p>
                      <InviteTable
                        rows={waiting}
                        busy={busy}
                        perm="users.create"
                        onAgain={(r) => { void onInviteAgain(r); }}
                        onCancel={setCancelRow}
                      />
                    </div>
                  ) : canDo("users.create") && (
                    <div className={styles.stack}>
                      <StoreRolePicker
                        value={pick}
                        onChange={(v) => { setPick(v); if (roleError) setRoleError(null); }}
                        disabled={busy}
                        error={roleError}
                        hint={t("employee.canSignInHint")}
                      />
                      {existing?.email ? (
                        <div>
                          <Button
                            type="button" size="sm"
                            onClick={() => { void onInvite(); }}
                            busy={busy} disabled={busy}
                          >
                            {t("employee.sendInviteTo", { email: existing.email })}
                          </Button>
                        </div>
                      ) : (
                        <p className={styles.note}>{t("employee.needEmailFirst")}</p>
                      )}
                    </div>
                  )}
                  {loginOnly.length > 0 && (
                    <Field label={t("employee.linkExisting")}>
                      <div className={styles.linkRow}>
                        <Select
                          value={linkPick}
                          onChange={(e) => setLinkPick(e.target.value)}
                          disabled={busy}
                        >
                          <option value="">{t("common.selectPlaceholder")}</option>
                          {loginOnly.map((u) => (
                            <option key={u.user_id} value={u.user_id}>
                              {u.username}
                              {u.full_name ? ` (${u.full_name})` : ""}
                            </option>
                          ))}
                        </Select>
                        <Button
                          type="button" tone="secondary" size="sm"
                          onClick={() => { void onLink(); }}
                          disabled={busy || !linkPick}
                        >
                          {t("employee.link")}
                        </Button>
                      </div>
                    </Field>
                  )}
                </div>
              )}
            </Section>
          </Card>
        )}

        <FormActions
          guard={guard}
          note={t("employee.saveNote")}
        >
          <Button
            type="button" tone="secondary"
            onClick={() => guard.confirmLeave(() => navigate("/employees"))}
            disabled={busy}
          >
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy}>
            {busy ? t("common.saving") : t("common.saveChanges")}
          </Button>
        </FormActions>
      </form>
      <ConfirmDialog
        open={cancelRow != null}
        title={t("invite.cancelTitle")}
        message={t("invite.cancelBody", { email: cancelRow?.email ?? "" })}
        confirmLabel={t("invite.cancel")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { if (cancelRow) void onCancelInvite(cancelRow); }}
        onCancel={() => setCancelRow(null)}
      />
      {existing?.login && (
        <Modal
          open={
            tab === "login" && !accessClosed && !confirmUnlink
            && existing.login.can_manage !== false && canDo("users.update")
          }
          onClose={() => setAccessClosed(true)}
          title={t("employee.editLogin")}
          size="lg"
        >
          <LoginAccessForm
            key={existing.login.user_id}
            uid={existing.login.user_id}
            inPopup
            top={(user) => (
              <>
                <span>
                  <span className="ds-muted">{t("userForm.signsInWith")}</span>{" "}
                  <strong>{user.username}</strong>
                </span>
                <Button
                  type="button" tone="secondary" size="sm"
                  perm="users.update"
                  onClick={() => setConfirmUnlink(true)}
                  disabled={busy}
                >
                  {t("employee.unlinkLogin")}
                </Button>
              </>
            )}
            onSaved={() => setAccessClosed(true)}
            onCancel={() => setAccessClosed(true)}
          />
        </Modal>
      )}
      <ConfirmDialog
        open={confirmUnlink}
        title={t("employee.unlinkTitle")}
        message={t("employee.unlinkBody")}
        confirmLabel={t("employee.unlink")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void onUnlink(); }}
        onCancel={() => setConfirmUnlink(false)}
      />
    </PageShell>
  );
}
