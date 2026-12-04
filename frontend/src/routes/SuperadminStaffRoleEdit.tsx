import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  STAFF_KEYS, createStaffRole, updateStaffRole, useStaffAreas, useStaffRole,
} from "../api/staff";
import { PermissionMatrixTable } from "../components/PermissionMatrixTable";
import { PageCrumbs } from "../components/PageCrumbs";
import {
  Alert, Button, Card, ErrorState, Field, FormActions, Input, Loading,
  PageHeader, PageShell, TabsBar, TabsButton, useToast,
} from "../components/ui";
import { canDo } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { toggleMatrixCell } from "../lib/permissions";
import { fmtNumber } from "../lib/formatters";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import { tn, useT } from "../i18n";
import styles from "./RoleEdit.module.css";

// /app/superadmin/staff/roles/:roleId — one staff role ("new" makes
// one): its name and the superadmin features it allows.
//
// Two tabs (owner, 2026-12-02): Platform, the superadmin features;
// Store, what a member may do while signed in as a store user. There
// they get only what that user may do AND what the Store tab allows.
// The tab is in the URL (?tab=store), so it can be linked.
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
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "store" ? "store" : "platform";
  function pickTab(next: "platform" | "store") {
    setParams((p) => {
      const n = new URLSearchParams(p);
      if (next === "store") n.set("tab", "store");
      else n.delete("tab");
      return n;
    }, { replace: true });
  }

  const [name, setName] = useState("");
  const [matrix, setMatrix] = useState<Matrix>({});
  const [storeMatrix, setStoreMatrix] = useState<Matrix>({});
  const [baseline, setBaseline] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState(false);

  useEffect(() => {
    if (isNew) {
      setBaseline(JSON.stringify({ name: "", grants: [], store: [] })); // eslint-disable-line react-hooks/set-state-in-effect -- a new role starts empty
      return;
    }
    if (!role.data) return;
    const r = role.data.role;
    setName(r.name);
    setMatrix(toMatrix(r.grants));
    setStoreMatrix(toMatrix(r.store_grants));
    setBaseline(JSON.stringify({ name: r.name, grants: r.grants, store: r.store_grants }));
  }, [isNew, role.data]);

  const mine = useMemo(() => new Set(areas.data?.mine ?? []), [areas.data]);
  const mineStore = useMemo(() => new Set(areas.data?.mine_store ?? []), [areas.data]);
  const isSuperadmin = areas.data?.is_superadmin ?? false;
  const available = (area: string, action: string) =>
    isSuperadmin || mine.has(`${area}.${action}`);
  const availableStore = (resource: string, action: string) =>
    isSuperadmin || mineStore.has(`${resource}.${action}`);

  const allAreas = (areas.data?.groups ?? []).flatMap((g) => g.areas.map((a) => a.area));
  const allStore = (areas.data?.store_areas ?? []).map((a) => a.area);
  // A staff user sees only the areas they hold something in.
  const shown = allAreas.filter((a) => ACTIONS.some((act) => available(a, act)));
  const shownStore = allStore.filter((r) => ACTIONS.some((act) => availableStore(r, act)));
  const hiddenCount = toGrants(matrix).filter((g) => {
    const [a, act] = g.split(".");
    return !available(a, act);
  }).length + toGrants(storeMatrix).filter((g) => {
    const [r, act] = g.split(".");
    return !availableStore(r, act);
  }).length;

  const isMine = role.data?.role.is_mine ?? false;
  const readOnly = isMine || !canDo(isNew ? "sa_staff_roles.create" : "sa_staff_roles.update");
  const grants = toGrants(matrix);
  const storeGrants = toGrants(storeMatrix);
  const isDirty = baseline !== ""
    && JSON.stringify({ name: name.trim(), grants, store: storeGrants }) !== baseline;
  const guard = useUnsavedGuard(isDirty && !busy);

  function backToList() {
    navigate("/superadmin/staff/roles");
  }

  function toggle(area: string, action: string) {
    if (readOnly || !available(area, action)) return;
    setMatrix((m) => ({ ...m, [area]: toggleMatrixCell(m[area], action, area) }));
  }

  function toggleStore(resource: string, action: string) {
    if (readOnly || !availableStore(resource, action)) return;
    setStoreMatrix((m) => ({
      ...m, [resource]: toggleMatrixCell(m[resource], action, resource),
    }));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTried(true);
    if (!name.trim() || readOnly) return;
    setBusy(true);
    setError(null);
    try {
      const saved = isNew
        ? await createStaffRole(name.trim(), grants, storeGrants)
        : await updateStaffRole(id as number, name.trim(), grants, storeGrants);
      qc.setQueryData(STAFF_KEYS.role(saved.role.id), saved);
      await qc.invalidateQueries({ queryKey: STAFF_KEYS.roles });
      setBaseline(JSON.stringify({
        name: saved.role.name, grants: saved.role.grants, store: saved.role.store_grants,
      }));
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
      <PageHeader title={title} subtitle={t("staffRoles.editSubtitle")} />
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
            {!isSuperadmin && !isMine && (
              <Alert tone="info">
                {hiddenCount > 0
                  ? tn("staffRoles.hiddenBoxes", hiddenCount, fmtNumber)
                  : t("staffRoles.onlyYours")}
              </Alert>
            )}
            <TabsBar>
              <TabsButton active={tab === "platform"} onClick={() => pickTab("platform")}>
                {t("staffRoles.tabPlatform")}
              </TabsButton>
              <TabsButton active={tab === "store"} onClick={() => pickTab("store")}>
                {t("staffRoles.tabStore")}
              </TabsButton>
            </TabsBar>
            {tab === "platform" ? (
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
            ) : (
              <>
                <p className={styles.muted}>{t("staffRoles.storeTabNote")}</p>
                <PermissionMatrixTable
                  resources={shownStore}
                  actions={ACTIONS}
                  checked={(r, a) => storeMatrix[r]?.[a] ?? false}
                  onToggle={toggleStore}
                  disabled={busy || readOnly}
                  available={availableStore}
                  resourceHeader={t("staffRoles.storeFeature")}
                  ariaContext={`${title} · ${t("staffRoles.tabStore")}`}
                  grouped
                />
              </>
            )}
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

