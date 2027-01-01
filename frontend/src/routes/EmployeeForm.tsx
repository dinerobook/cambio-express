import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  linkEmployeeLogin, memberIsYours, refreshPeople, unlinkEmployeeLogin, updateEmployee,
  useEmployees, type EmployeeUpdateBody,
} from "../api/employees";
import {
  againBody, cancelInvite, sendInvite, useStoreInvites, type StoreInviteRow,
} from "../api/invites";
import { canDo } from "../lib/access";
import { updateAdminUser } from "../api/admin";
import { MIN_PASSWORD, serverFieldErrors } from "../lib/loginFields";
import { choiceFromPick, type RolePick } from "../lib/rolePick";
import { StoreRolePicker } from "../components/StoreRolePicker";
import { LoginAccessFields } from "../components/LoginAccessForm";
import { showFirstError } from "../lib/showFirstError";
import { useLoginAccess } from "../lib/useLoginAccess";
import { InviteTable } from "../components/StoreInvites";
import { MemberJobDialog, type MemberJob } from "../components/StoreMember";
import { apiErrorMessage } from "../lib/api";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { accountTypeLabel } from "../lib/permissions";
import {
  InfoTip,
  Alert, Button, Card, ConfirmDialog, ErrorState, Field,
  FormActions, PageHeader, PageShell, PageSkeleton, PasswordInput,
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
import { leftAt } from "../lib/places";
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
// they sign in). A login's role and access are right on that tab's
// card, with Unlink beside the sign-in: no popup, and no button to
// open one (owner, 2026-12-23). The boxes are the shared
// LoginAccessFields, also behind the old /admin/users/:uid/edit page.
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
  // Somebody on the list twice: the logins whose own line has no pay on
  // it can be joined with this person (the server looks for hours too).
  const joinable = (list.data?.rows ?? []).filter((r) => r.id !== empId
    && r.login != null && !r.login.from_other_store && r.login.can_manage
    && !r.payroll_enabled);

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
  const [emailError, setEmailError] = useState<string | null>(null);
  const [memberJob, setMemberJob] = useState<MemberJob | null>(null);
  const waiting = (invites.data?.rows ?? []).filter((r) => r.store_employee_id === empId);

  const [searchParams, setSearchParams] = useSearchParams();
  const tab = resolveEmployeeTab(searchParams.get("tab"), true);

  function goTab(next: EmployeeTabKey) {
    const p = new URLSearchParams(searchParams);
    if (next === "profile") p.delete("tab");
    else p.set("tab", next);
    setSearchParams(p, { replace: true });
  }

  // What the boxes were filled with, and whose. A list that comes back
  // while somebody types (a role saved, a login linked) refreshes only
  // the boxes nobody touched.
  const filled = useRef<{ id: number; from: EmployeeDraft } | null>(null);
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
      payroll_enabled: existing.payroll_enabled,
    };
    const was = filled.current?.id === existing.id ? filled.current.from : null;
    filled.current = { id: existing.id, from: hydrated };
     
    setDraft((d) => (was == null ? hydrated : {
      ...hydrated,
      ...Object.fromEntries(Object.entries(d).filter(
        ([key, value]) => value !== was[key as keyof EmployeeDraft],
      )),
    }));
    setBaseline(hydrated);
  }, [existing]);

  // A new password for the person's login, on the Profile card
  // (owner, 2026-12-09); blank keeps theirs.
  const [password, setPassword] = useState("");
  const [passwordError, setPasswordError] = useState<string | null>(null);
  // From another store: their login is not this store's to change, only
  // their role here.
  const fromOtherStore = existing?.login?.from_other_store === true;
  // Rank rule: a person above the viewer is shown, not edited; the
  // server refuses every box of theirs.
  const above = existing?.login?.can_manage === false;
  const canEditLogin = existing?.login != null && !fromOtherStore
    && !above && canDo("users.update");
  const access = useLoginAccess(canEditLogin ? existing.login?.user_id ?? null : null);
  const isDirty = JSON.stringify(draft) !== JSON.stringify(baseline)
    || password !== "" || access.isDirty;
  const guard = useUnsavedGuard(isDirty && !busy, {
    message: t("employee.unsavedMessage"),
  });

  function set<K extends keyof EmployeeDraft>(key: K, value: EmployeeDraft[K]) {
    setDraft((d) => ({ ...d, [key]: value }));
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
      showFirstError();
      return;
    }
    setNameError(null);
    if (password && password.length < MIN_PASSWORD) {
      setPasswordError(t("employee.passwordShort", { n: String(MIN_PASSWORD) }));
      goTab("profile");
      showFirstError();
      return;
    }
    setPasswordError(null);
    const badAddress = draftAddressErrors(draft);
    setAddressErrors(badAddress);
    if (Object.keys(badAddress).length) {
      goTab("profile");
      showFirstError();
      return;
    }
    setBusy(true);
    setServerError(null);
    // The login first: a role the store may not give is refused before
    // anything else here is stored.
    const withLogin = access.isDirty;
    if (withLogin) {
      const saved = await access.save();
      if (!saved.ok) {
        setServerError(saved.message);
        setBusy(false);
        goTab("login");
        showFirstError();
        return;
      }
    }
    try {
      const body: EmployeeUpdateBody = {
        name: draft.name,
        is_active: draft.is_active,
        hourly_rate: draft.hourly_rate,
        phone: draft.phone,
        ...draftAddressBody(draft),
        payroll_schedule: draft.payroll_schedule,
        payroll_enabled: draft.payroll_enabled,
      };
      if (!fromOtherStore) body.email = draft.email;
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
      refreshPeople(qc);
      guard.proceed(() => navigate(leftAt("/employees")));
    } catch (err) {
      const reason = apiErrorMessage(err, t("employee.saveFailed"));
      const badMail = serverFieldErrors(err)?.email;
      if (badMail) {
        setEmailError(badMail);
        goTab("profile");
      }
      setServerError(
        withLogin ? t("employee.loginSavedRestNot", { reason }) : reason,
      );
      showFirstError();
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
      refreshPeople(qc);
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
      refreshPeople(qc);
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

  // An account above the viewer's own is not theirs to unlink, and one
  // from another store is removed, not unlinked.
  const unlinkButton = !above && !fromOtherStore && (
    <Button
      type="button" tone="secondary" size="sm"
      perm="users.update"
      onClick={() => setConfirmUnlink(true)}
      disabled={busy}
    >
      {t("employee.unlinkLogin")}
    </Button>
  );

  return (
    <PageShell maxWidth="44rem">
      <PageCrumbs current={t("employee.editTitle")} />
      <PageHeader title={t("employee.editTitle")} />

      {serverError && (
        <div data-save-error tabIndex={-1}><Alert tone="error">{serverError}</Alert></div>
      )}
      {above && <Alert tone="info">{t("employee.above", { name: existing.name })}</Alert>}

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
              draft={draft} set={set} busy={busy || above}
              nameError={nameError}
              onNameEdit={() => { if (nameError) setNameError(null); }}
              emailError={emailError}
              onEmailEdit={() => { if (emailError) setEmailError(null); }}
              emailLocked={fromOtherStore}
              emailHint={fromOtherStore ? t("employee.emailTheirs") : undefined}
              addressErrors={addressErrors}
              onAddressEdit={(part) => {
                if (addressErrors[part]) setAddressErrors((e) => ({ ...e, [part]: undefined }));
              }}
              showActive
            />
            {canEditLogin && (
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
            <EmployeePayrollFields draft={draft} set={set} busy={busy || above} />
          </Card>
        )}

        {tab === "login" && (
          <Card>
            <Section title={t("employee.login")}>
              {existing?.login ? (
                canEditLogin ? (
                  <LoginAccessFields
                    access={access}
                    busy={busy}
                    top={(user) => (
                      <>
                        <span>
                          <span className="ds-muted">{t("userForm.signsInWith")}</span>{" "}
                          <strong>{user.username}</strong>
                        </span>
                        {unlinkButton}
                      </>
                    )}
                  />
                ) : (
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
                      {fromOtherStore && (
                        <>
                          {" "}
                          <Pill tone="neutral">{t("employee.fromOtherStore")}</Pill>{" "}
                          <InfoTip text={t("employee.fromOtherStoreNote")} />
                        </>
                      )}
                      {existing.login.store_role_name && (
                        <>
                          {" "}
                          <Pill tone="accent">{existing.login.store_role_name}</Pill>
                        </>
                      )}
                    </div>
                    {unlinkButton && <div>{unlinkButton}</div>}
                    {memberIsYours(existing.login) && (
                      <div className={styles.buttons}>
                        <Button
                          type="button" tone="secondary" size="sm" perm="users.update"
                          onClick={() => setMemberJob({ kind: "role", person: existing })}
                          disabled={busy}
                        >
                          {t("invite.changeRole")}
                        </Button>
                        <Button
                          type="button" tone="danger" size="sm" perm="users.update"
                          onClick={() => setMemberJob({ kind: "remove", person: existing })}
                          disabled={busy}
                        >
                          {t("invite.removeHere")}
                        </Button>
                      </div>
                    )}
                  </div>
                )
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
                  {joinable.length > 0 && (
                    <Field
                      label={t("employee.linkExisting")}
                      hint={t("employee.linkExistingHint")}
                    >
                      <div className={styles.linkRow}>
                        <Select
                          value={linkPick}
                          onChange={(e) => setLinkPick(e.target.value)}
                          disabled={busy}
                        >
                          <option value="">{t("common.selectPlaceholder")}</option>
                          {joinable.map((r) => r.login && (
                            <option key={r.login.user_id} value={r.login.user_id}>
                              {r.name === r.login.username
                                ? r.name : `${r.name} (${r.login.username})`}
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
          note={above ? undefined : t("employee.saveNote")}
        >
          <Button
            type="button" tone="secondary"
            onClick={() => guard.confirmLeave(() => navigate(leftAt("/employees")))}
            disabled={busy}
          >
            {above ? t("common.back") : t("common.cancel")}
          </Button>
          {!above && (
            <Button type="submit" busy={busy} disabled={busy}>
              {busy ? t("common.saving") : t("common.saveChanges")}
            </Button>
          )}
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
      <MemberJobDialog
        job={memberJob}
        onClose={() => setMemberJob(null)}
        onDone={(job) => {
          if (job.kind === "remove") guard.proceed(() => navigate(leftAt("/employees")));
        }}
      />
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
