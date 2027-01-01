import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  STAFF_KEYS, createStaffRole, updateStaffRole, useStaffAreas, useStaffRole,
} from "../api/staff";
import { PermissionMatrixTable } from "../components/PermissionMatrixTable";
import { PageCrumbs } from "../components/PageCrumbs";
import {
  Alert, Button, Card, ErrorState, Field, FormActions, Input, Loading,
  PageHeader, PageShell, useToast,
} from "../components/ui";
import { canDo } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { toggleMatrixCell } from "../lib/permissions";
import { fmtNumber } from "../lib/formatters";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import { leftAt } from "../lib/places";
import { tn, useT } from "../i18n";
import styles from "./RoleEdit.module.css";

// /app/superadmin/staff/roles/:roleId — one staff role ("new" makes
// one): its name and the superadmin features it allows.
//
// Platform permissions only (owner, 2026-12-07: "new role mein srif
// platform ki hi permission dikhe store ki nahi hata do edit mein se
// bhi"). A member signed in as a store user may do what that user may.
//
// A staff user sees and ticks only the boxes they hold themselves;
// a role's other boxes stay exactly as they are (the server keeps
// them, whatever is sent). Nobody edits the role they are in.

const ACTIONS = ["read", "create", "update", "delete"];
type Matrix = Record<string, Record<string, boolean>>;

function toMatrix(grants: string[]): Matrix {
  const m: Matrix = {};
  for (const g of grants) {
    const [area, action] = g.split(".");
    (m[area] ??= {})[action] = true;
  }
  return m;
}

function toGrants(m: Matrix): string[] {
  return Object.entries(m)
    .flatMap(([area, row]) => Object.entries(row).filter(([, on]) => on).map(([a]) => `${area}.${a}`))
    .sort();
}

export default function SuperadminStaffRoleEdit() {
  const t = useT();
  const { roleId = "new" } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const isNew = roleId === "new";
  const id = isNew ? null : Number(roleId);
  const areas = useStaffAreas();
  const role = useStaffRole(id);

  const [name, setName] = useState("");
  const [matrix, setMatrix] = useState<Matrix>({});
  const [baseline, setBaseline] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState(false);

  useEffect(() => {
    if (isNew) {
      setBaseline(JSON.stringify({ name: "", grants: [] })); // eslint-disable-line react-hooks/set-state-in-effect -- a new role starts empty
      return;
    }
    if (!role.data) return;
    const r = role.data.role;
    setName(r.name);
    setMatrix(toMatrix(r.grants));
    setBaseline(JSON.stringify({ name: r.name, grants: r.grants }));
  }, [isNew, role.data]);

  const mine = useMemo(() => new Set(areas.data?.mine ?? []), [areas.data]);
  const isSuperadmin = areas.data?.is_superadmin ?? false;
  const available = (area: string, action: string) =>
    isSuperadmin || mine.has(`${area}.${action}`);

  const allAreas = (areas.data?.groups ?? []).flatMap((g) => g.areas.map((a) => a.area));
  // A staff user sees only the areas they hold something in.
  const shown = allAreas.filter((a) => ACTIONS.some((act) => available(a, act)));
  const hiddenCount = toGrants(matrix).filter((g) => {
    const [a, act] = g.split(".");
    return !available(a, act);
  }).length;

  const isMine = role.data?.role.is_mine ?? false;
  // A role someone outside the viewer's team has is not theirs to
  // change (the server refuses it): it opens read-only, saying why.
  const notYours = !isNew && !isMine && role.data != null && !role.data.role.can_edit;
  const readOnly = isMine || notYours
    || !canDo(isNew ? "sa_staff_roles.create" : "sa_staff_roles.update");
  const grants = toGrants(matrix);
  const isDirty = baseline !== ""
    && JSON.stringify({ name: name.trim(), grants }) !== baseline;
  const guard = useUnsavedGuard(isDirty && !busy);

  function backToList() {
    navigate(leftAt("/superadmin/staff/roles"));
  }

  function toggle(area: string, action: string) {
    if (readOnly || !available(area, action)) return;
    setMatrix((m) => ({ ...m, [area]: toggleMatrixCell(m[area], action, area) }));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTried(true);
    if (!name.trim() || readOnly) return;
    setBusy(true);
    setError(null);
    try {
      const saved = isNew
        ? await createStaffRole(name.trim(), grants)
        : await updateStaffRole(id as number, name.trim(), grants);
      qc.setQueryData(STAFF_KEYS.role(saved.role.id), saved);
      await qc.invalidateQueries({ queryKey: STAFF_KEYS.roles });
      // The Team list shows each person's role by name: a rename
      // shows there at once (L2).
      void qc.invalidateQueries({ queryKey: STAFF_KEYS.list });
      setBaseline(JSON.stringify({ name: saved.role.name, grants: saved.role.grants }));
      toast({
        message: isNew
          ? t("staffRoles.created", { name: saved.role.name })
          : t("staffRoles.saved", { name: saved.role.name }),
        tone: "success",
      });
      guard.proceed(backToList);
    } catch (err) {
      setError(apiErrorMessage(err, t("staffRoles.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  const title = isNew ? t("staffRoles.newTitle") : (role.data?.role.name ?? t("staffRoles.title"));
  const head = (
    <>
      <PageCrumbs under="/superadmin/staff" current={title} />
      <PageHeader title={title} tip={t("staffRoles.editSubtitle")} />
    </>
  );

  if (areas.isLoading || (!isNew && role.isLoading)) {
    return <PageShell>{head}<Loading /></PageShell>;
  }
  if (areas.isError || (!isNew && (role.isError || !role.data))) {
    return (
      <PageShell>
        {head}
        <ErrorState
          message={apiErrorMessage(role.error ?? areas.error, t("staffRoles.loadFailed"))}
          onRetry={() => { void role.refetch(); void areas.refetch(); }}
        />
      </PageShell>
    );
  }

  const members = role.data?.member_list ?? [];

  return (
    <PageShell>
      {head}
      <form onSubmit={(e) => { void onSubmit(e); }} className={styles.layout} noValidate>
        <Card>
          <div className={styles.grid}>
            {error && <Alert tone="error">{error}</Alert>}
            {isMine && <Alert tone="info">{t("staffRoles.ownRole")}</Alert>}
            {notYours && <Alert tone="info">{t("staffRoles.notYours")}</Alert>}
            {!isSuperadmin && !isMine && !notYours && (
              <Alert tone="info">
                {hiddenCount > 0
                  ? tn("staffRoles.hiddenBoxes", hiddenCount, fmtNumber)
                  : t("staffRoles.onlyYours")}
              </Alert>
            )}
            <PermissionMatrixTable
              resources={shown}
              actions={ACTIONS}
              checked={(r, a) => matrix[r]?.[a] ?? false}
              onToggle={toggle}
              disabled={busy || readOnly}
              available={available}
              resourceHeader={t("staffRoles.feature")}
              ariaContext={title}
              grouped
            />
          </div>
        </Card>

        <aside className={styles.side}>
          <Card>
            <div className={styles.grid}>
              <Field
                label={t("staffRoles.name")}
                hint={t("staffRoles.nameHint")}
                error={tried && !name.trim() ? t("staffRoles.nameNeeded") : null}
                required
              >
                <Input
                  value={name}
                  maxLength={60}
                  disabled={busy || readOnly}
                  placeholder={t("staffRoles.namePlaceholder")}
                  onChange={(e) => setName(e.target.value)}
                />
              </Field>
              {!isNew && (
                <div>
                  <div className={styles.label}>{t("staffRoles.inRole")}</div>
                  {members.length === 0 ? (
                    <p className={styles.muted}>{t("staffRoles.nobody")}</p>
                  ) : (
                    <ul className={styles.members}>
                      {members.map((m) => <li key={m.id}>{m.full_name || m.username}</li>)}
                    </ul>
                  )}
                </div>
              )}
              {!readOnly && members.length > 0 && (
                <p className={styles.muted}>
                  {tn("staffRoles.changesApply", members.length, fmtNumber)}
                </p>
              )}
              {/* Read-only: one way back instead of a dead end. */}
              {readOnly && (
                <Button tone="secondary" type="button" onClick={backToList}>
                  {t("staffRoles.backToRoles")}
                </Button>
              )}
              {!readOnly && (
                <FormActions guard={guard}>
                  <Button
                    tone="secondary" type="button" disabled={busy}
                    onClick={() => guard.confirmLeave(backToList)}
                  >
                    {t("common.cancel")}
                  </Button>
                  <Button type="submit" busy={busy} disabled={busy || (!isNew && !isDirty)}>
                    {isNew ? t("staffRoles.create") : t("staffRoles.save")}
                  </Button>
                </FormActions>
              )}
            </div>
          </Card>
        </aside>
      </form>
    </PageShell>
  );
}

