import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { addressBody, addressOf } from "../lib/address";

import {
  STAFF_KEYS, createStaff, deleteStaff, roleFits, updateStaff, useStaffAreas,
  useStaffList, useStaffRoles, type StaffList, type StaffRoleRow,
  type StaffRow,
} from "../api/staff";
import {
  Alert, Button, ButtonLink, Card, ConfirmDialog, DataTable, ErrorState, Field,
  Loading, Modal, ModalActions, PageHeader, PageShell, Pill, RowActions,
  Select, Switch, useToast,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { TeamTabs } from "../components/TeamTabs";
import { LoginFields } from "../components/LoginFields";
import {
  loginFieldErrors, serverFieldErrors, type LoginFieldValues,
} from "../lib/loginFields";
import { canDo } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { formatTimestamp } from "../lib/datetime";
import { signInNames } from "../lib/signInNames";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";
import styles from "./SuperadminStaff.module.css";

// /app/superadmin/staff — the Users page's Team tab: the people who
// work for the superadmin (owner, 2026-12-05: Users and Staff are one
// page, TeamTabs).
//
// A staff login signs in with a password (no 2FA), has no store,
// and does only what its staff role allows. The superadmin sees
// every staff login; a staff user sees only the staff they made and
// the staff those made (owner, 2026-11-30), and gives only roles that
// fit inside their own.

export default function SuperadminStaff() {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const list = useStaffList();
  const roles = useStaffRoles();
  const areas = useStaffAreas();
  const [editing, setEditing] = useState<StaffRow | "new" | null>(null);
  const [deleting, setDeleting] = useState<StaffRow | null>(null);
  const [busy, setBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const canCreate = canDo("sa_staff.create");
  const roleList = roles.data?.roles ?? [];

  function replace(next: StaffList) {
    qc.setQueryData(STAFF_KEYS.list, next);
    // Member counts on the roles tab follow who has which role.
    void qc.invalidateQueries({ queryKey: STAFF_KEYS.roles });
  }

  const addButton = canCreate && roleList.length > 0 ? (
    <Button onClick={() => setEditing("new")}>{t("staff.add")}</Button>
  ) : null;

  const head = (
    <>
      <PageCrumbs />
      <PageHeader
        title={navWord("Team")}
        tip={t("staff.subtitle")}
        actions={addButton}
      />
      <TeamTabs />
    </>
  );

  if (list.isLoading || roles.isLoading || areas.isLoading) {
    return <PageShell>{head}<Loading /></PageShell>;
  }
  // Any of the three failing leaves the page unable to add or edit
  // anyone (no roles to pick, no permissions to compare), so each
  // shows its own error with a retry instead of an empty form (L1).
  const failed = list.isError || !list.data
    ? { q: list, message: t("staff.loadFailed") }
    : roles.isError || !roles.data
      ? { q: roles, message: t("staffRoles.loadFailed") }
      : areas.isError || !areas.data
        ? { q: areas, message: t("staff.areasLoadFailed") }
        : null;
  if (failed || !list.data) {
    return (
      <PageShell>
        {head}
        <ErrorState
          message={apiErrorMessage(failed?.q.error, failed?.message ?? t("staff.loadFailed"))}
          onRetry={() => { void failed?.q.refetch(); }}
          busy={failed?.q.isFetching}
        />
      </PageShell>
    );
  }

  async function onDelete() {
    if (!deleting) return;
    setBusy(true);
    setDeleteError(null);
    try {
      replace(await deleteStaff(deleting.id));
      toast({ message: t("staff.deleted", { name: deleting.full_name || deleting.username }), tone: "success" });
      setDeleting(null);
    } catch (err) {
      setDeleteError(apiErrorMessage(err, t("staff.deleteFailed")));
    } finally {
      setBusy(false);
    }
  }

  const staff = list.data.staff;

  return (
    <PageShell>
      {head}

      <Card>
        <DataTable
          columns={[
            {
              key: "name", header: t("staff.colName"),
              sortBy: (s) => s.full_name || s.username,
              render: (s) => (
                <span className={styles.name}>
                  {s.full_name || s.username}
                  {!s.is_active && <Pill tone="neutral">{t("staff.off")}</Pill>}
                </span>
              ),
            },
            {
              key: "login", header: t("staff.colLogin"),
              render: (s) => (
                <span className={styles.meta}>{signInNames(s)}</span>
              ),
            },
            {
              key: "role", header: t("staff.colRole"),
              render: (s) => (
                <span className={styles.name}>
                  <Pill tone={s.role_name ? "accent" : "warning"}>{s.role_name || t("staff.noRole")}</Pill>
                  {/* A role with permissions the viewer lacks: theirs
                      to see, not to change (the server refuses it). */}
                  {!s.can_manage && <Pill tone="neutral">{t("staff.aboveYou")}</Pill>}
                </span>
              ),
            },
            {
              key: "last", header: t("staff.colLastSignIn"),
              sortBy: (s) => s.last_login_at ?? "", sortFirst: "desc",
              render: (s) => (
                <span className={styles.meta}>
                  {s.last_login_at ? formatTimestamp(s.last_login_at) : t("staff.neverSignedIn")}
                </span>
              ),
            },
            {
              key: "by", header: t("staff.colMadeBy"),
              render: (s) => <span className={styles.meta}>{s.created_by_name || "—"}</span>,
            },
            {
              key: "actions", header: "", label: "", align: "right",
              render: (s) => (
                <RowActions
                  title={s.full_name || s.username}
                  actions={[{
                    label: t("staff.delete"),
                    perm: "sa_staff.delete",
                    tone: "danger",
                    hidden: !s.can_delete,
                    onClick: () => { setDeleteError(null); setDeleting(s); },
                  }]}
                />
              ),
            },
          ]}
          rows={staff}
          rowKey={(s) => s.id}
          // The row opens the person (UI-STANDARDS §7 "Opening a row").
          onRowClick={canDo("sa_staff.update") ? (s) => setEditing(s) : undefined}
          // A login whose role is above the viewer's is shown, not
          // opened: the server refuses any change to it (H1).
          rowOpens={(s) => s.can_manage}
          rowLabel={(s) => t("common.openNamed", { name: s.full_name || s.username })}
          emptyTitle={t("staff.none")}
          // No role yet: nobody can be added, so the empty state says
          // so and opens New role (no dead end).
          emptyBody={roleList.length === 0 && canDo("sa_staff_roles.create") ? (
            <span className={styles.emptyBody}>
              <span>{t("staff.needRole")}</span>
              <ButtonLink tone="primary" to="/superadmin/staff/roles/new" perm="sa_staff_roles.create">
                {t("staff.makeRole")}
              </ButtonLink>
            </span>
          ) : t("staff.noneBody")}
        />
      </Card>

      {editing && (
        <StaffForm
          person={editing === "new" ? null : editing}
          roles={roleList}
          mine={areas.data?.mine ?? []}
          isSuperadmin={areas.data?.is_superadmin ?? false}
          onClose={() => setEditing(null)}
          onSaved={(next, name, created) => {
            replace(next);
            setEditing(null);
            toast({
              message: created ? t("staff.added", { name }) : t("staff.saved"),
              tone: "success",
            });
          }}
        />
      )}

      <ConfirmDialog
        open={deleting != null}
        title={t("staff.deleteTitle", { name: deleting?.full_name || deleting?.username || "" })}
        message={deleting && deleting.goes_with.length > 0
          ? t("staff.deleteMessageWith", { names: deleting.goes_with.join(", ") })
          : t("staff.deleteMessage")}
        confirmLabel={t("staff.delete")}
        confirmTone="danger"
        busy={busy}
        error={deleteError}
        onConfirm={() => { void onDelete(); }}
        onCancel={() => setDeleting(null)}
      />
    </PageShell>
  );
}


/** Add a staff login, or change one: name, email, role, on / off and
 *  a new password. The username is fixed once made (sign-in finds a
 *  login by it). */
function StaffForm({
  person, roles, mine, isSuperadmin, onClose, onSaved,
}: {
  person: StaffRow | null;
  roles: StaffRoleRow[];
  mine: string[];
  isSuperadmin: boolean;
  onClose: () => void;
  onSaved: (next: StaffList, name: string, created: boolean) => void;
}) {
  const t = useT();
  const isNew = person == null;
  // The same five fields as every new login (owner, 2026-12-06).
  const [login, setLogin] = useState<LoginFieldValues>({
    full_name: person?.full_name ?? "",
    email: person?.email ?? "",
    phone: person?.phone ?? "",
    ...addressOf(person ?? {}),
    password: "",
  });
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [roleId, setRoleId] = useState<string>(
    person?.role_id != null ? String(person.role_id) : "",
  );
  const [active, setActive] = useState(person?.is_active ?? true);
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loginErrors = loginFieldErrors(login, { edit: !isNew });
  const roleError = !roleId ? t("staff.roleNeeded") : null;
  const valid = !roleError && Object.keys(loginErrors).length === 0;
  const show = (e: string | null) => (tried ? e : null);
  const shownLoginErrors = tried ? { ...serverErrors, ...loginErrors } : serverErrors;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTried(true);
    if (!valid) return;
    setBusy(true);
    setError(null);
    setServerErrors({});
    try {
      const name = login.full_name.trim();
      const fields = {
        full_name: login.full_name.trim(),
        email: login.email.trim(),
        phone: login.phone.trim(),
        ...addressBody(login),
      };
      if (isNew) {
        onSaved(await createStaff({
          ...fields, password: login.password, role_id: Number(roleId),
        }), name, true);
      } else {
        onSaved(await updateStaff(person.id, {
          ...fields,
          role_id: Number(roleId),
          is_active: active,
          ...(login.password ? { password: login.password } : {}),
        }), name, false);
      }
    } catch (err) {
      const fields = serverFieldErrors(err);
      if (fields) setServerErrors(fields);
      else setError(apiErrorMessage(err, t("staff.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={isNew ? t("staff.addTitle") : t("staff.editTitle", { name: person.full_name || person.username })}
      disabled={busy}
    >
      <form className={styles.form} onSubmit={(e) => { void onSubmit(e); }} noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <LoginFields
          value={login}
          onChange={(next, key) => {
            setLogin(next);
            if (serverErrors[key]) {
              setServerErrors((e) => { const n = { ...e }; delete n[key]; return n; });
            }
          }}
          errors={shownLoginErrors}
          disabled={busy}
          edit={!isNew}
          // A login made since 2026-12-06 signs in with its email (and
          // the username follows a changed email); an older one also
          // has its own username, and both sign it in.
          emailHint={!isNew && person.username.toLowerCase() !== person.email.toLowerCase()
            ? t("staff.signsInAs", { username: person.username })
            : undefined}
          // Role belongs with what must be filled, right after the
          // email; phone and address are optional and fold away.
          afterEmail={(
            <Field
              label={t("staff.role")}
              hint={isSuperadmin ? undefined : t("staff.roleHint")}
              error={show(roleError)}
              required
            >
              <Select value={roleId} onChange={(e) => setRoleId(e.target.value)} disabled={busy}>
                <option value="">{t("staff.pickRole")}</option>
                {roles.map((r) => (
                  <option key={r.id} value={r.id} disabled={!roleFits(r, mine, isSuperadmin)}>
                    {roleFits(r, mine, isSuperadmin)
                      ? r.name
                      : t("staff.roleTooBig", { name: r.name })}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          foldOptional
        />
        {!isNew && (
          <Switch checked={active} onChange={setActive}>
            {t("staff.canSignIn")}
          </Switch>
        )}
        <ModalActions>
          <Button tone="secondary" type="button" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy}>
            {isNew ? t("staff.addSubmit") : t("staff.save")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
