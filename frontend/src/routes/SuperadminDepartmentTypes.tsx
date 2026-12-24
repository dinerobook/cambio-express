import { useRef, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { fmtNumber } from "../lib/formatters";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import {
  groupExample, groupName, groupedTypes, ratePercentText, typeName,
} from "../lib/departmentTypes";
import type { components } from "../api/openapi";
import {
  Alert, Button, Checkbox, ConfirmDialog, DataTable, ErrorState, Field, Input,
  Modal, ModalActions, PageHeader, PageShell, PageSkeleton, Pill, RowActions,
  Section, Select, useToast, type DataColumn,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { navWord } from "../i18n/navWords";
import { t, tn, useT, type MessageKey } from "../i18n";
import styles from "./SuperadminDepartmentTypes.module.css";

// /superadmin/department-types — the retail department types every
// store picks from, each with its rules (owner, 2026-12-10: "Super
// Admin creates and manages Department Types from a UI screen … no
// hardcoded enums"; "Sirf superadmin, sab stores ke liye"). The groups
// the types sit under are the superadmin's too (owner, 2026-12-14:
// "superadmin khud group bana aur badal sake"): add, rename, order, and
// delete one no type sits in. A group is an answer to the department
// form's one question (owner, 2026-12-23), so it has an example too.

type TypeRow = components["schemas"]["DepartmentTypeRow"];
type GroupRow = components["schemas"]["DepartmentTypeGroupRow"];
type TypeList = components["schemas"]["DepartmentTypeListResponse"];
type RevenueMode = TypeRow["revenue_mode"];
type TypeChanges = components["schemas"]["DepartmentTypeChangesResponse"];

const MODES: { key: RevenueMode; label: MessageKey; hint: MessageKey }[] = [
  { key: "full_sale", label: "dtype.mode.full_sale", hint: "dtype.modeHint.full_sale" },
  { key: "commission_only", label: "dtype.mode.commission_only", hint: "dtype.modeHint.commission_only" },
  { key: "pass_through", label: "dtype.mode.pass_through", hint: "dtype.modeHint.pass_through" },
  { key: "offset_expense", label: "dtype.mode.offset_expense", hint: "dtype.modeHint.offset_expense" },
];

const KEY = ["superadmin", "department-types"] as const;

export default function SuperadminDepartmentTypes() {
  useT();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const list = useQuery<TypeList>({
    queryKey: KEY,
    queryFn: () => api<TypeList>("/api/v2/superadmin/department-types"),
    enabled: canDo("sa_department_types.read"),
  });
  const [editing, setEditing] = useState<TypeRow | "new" | null>(null);
  const [deleting, setDeleting] = useState<TypeRow | null>(null);
  const [editingGroup, setEditingGroup] = useState<GroupRow | "new" | null>(null);
  const [deletingGroup, setDeletingGroup] = useState<GroupRow | null>(null);
  const [busy, setBusy] = useState(false);
  const moving = useRef(false);
  const [movingGroup, setMovingGroup] = useState(false);
  const title = navWord("Department types");
  const types = list.data?.types ?? [];
  const groups = list.data?.groups ?? [];

  function refresh() {
    void qc.invalidateQueries({ queryKey: KEY });
    void qc.invalidateQueries({ queryKey: ["dayclose", "department-types"] });
  }

  async function doDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await api(`/api/v2/superadmin/department-types/${deleting.id}`, { method: "DELETE" });
      toast({ message: t("dtype.deleted", { name: typeName(deleting.key, types) }), tone: "success" });
      setDeleting(null);
      refresh();
    } catch (err) {
      toastApiError(err, t("dtype.deleteFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function doDeleteGroup() {
    if (!deletingGroup) return;
    setBusy(true);
    try {
      await api(`/api/v2/superadmin/department-type-groups/${deletingGroup.id}`, { method: "DELETE" });
      toast({ message: t("dtype.groupDeleted", { name: groupName(deletingGroup) }), tone: "success" });
      setDeletingGroup(null);
      refresh();
    } catch (err) {
      toastApiError(err, t("dtype.groupDeleteFailed"));
    } finally {
      setBusy(false);
    }
  }

  /** Move a group one place up (-1) or down (+1). One move at a time,
   *  from the order as it stands now (the cache a finished move just
   *  wrote), never the order this render started with: a quick second
   *  click used to send a stale list. */
  async function moveGroup(group: GroupRow, step: -1 | 1) {
    if (moving.current) return;
    const current = qc.getQueryData<TypeList>(KEY)?.groups ?? groups;
    const ids = current.map((g) => g.id);
    const at = ids.indexOf(group.id);
    const to = at + step;
    if (at < 0 || to < 0 || to >= ids.length) return;
    [ids[at], ids[to]] = [ids[to], ids[at]];
    moving.current = true;
    setMovingGroup(true);
    try {
      const next = await api<TypeList>("/api/v2/superadmin/department-type-groups", {
        method: "PUT", json: { ids },
      });
      qc.setQueryData(KEY, next);
      void qc.invalidateQueries({ queryKey: ["dayclose", "department-types"] });
    } catch (err) {
      toastApiError(err, t("dtype.groupMoveFailed"));
      refresh();
    } finally {
      moving.current = false;
      setMovingGroup(false);
    }
  }

  const canEdit = canDo("sa_department_types.update");

  const columns: DataColumn<TypeRow>[] = [
    {
      key: "name", header: t("common.name"), label: t("common.name"),
      render: (r) => typeName(r.key, types),
    },
    // The group is each table's heading.
    {
      key: "mode", header: t("dtype.revenue"), label: t("dtype.revenue"),
      render: (r) => (
        <span>
          {t(MODES.find((m) => m.key === r.revenue_mode)?.label ?? "dtype.mode.full_sale")}
          {r.commission_rate != null && (
            <span className="ds-mono"> · {ratePercentText(r.commission_rate)}%</span>
          )}
        </span>
      ),
    },
    {
      key: "rules", header: t("dtype.rules"), label: t("dtype.rules"),
      render: (r) => (
        <span className={styles.pills}>
          <Pill tone={r.allow_tax ? "accent" : "neutral"}>
            {r.allow_tax ? t("dtype.taxAllowed") : t("dtype.noTax")}
          </Pill>
          {r.default_track_inventory && <Pill tone="neutral">{t("dtype.inventory")}</Pill>}
          {r.allow_negative_sales && <Pill tone="neutral">{t("dtype.negative")}</Pill>}
          {r.enable_margin && <Pill tone="neutral">{t("dtype.margin")}</Pill>}
          {r.book_side === "out" && <Pill tone="neutral">{t("dtype.side.out")}</Pill>}
        </span>
      ),
    },
    {
      key: "used", header: t("dtype.used"), label: t("dtype.used"), align: "right",
      // Departments stores still use; Delete counts deleted ones too.
      render: (r) => <span className="ds-mono">{fmtNumber(r.active_department_count)}</span>,
    },
    {
      key: "actions", header: "", label: "", align: "right",
      // The row opens Edit (UI-STANDARDS §7); Delete is the row's
      // other job, off (saying why) while any department, deleted
      // ones too, has the type: the same count the server checks.
      render: (r) => (
        <RowActions
          title={typeName(r.key, types)}
          actions={[
            {
              label: r.department_count > 0
                ? tn("dtype.deleteBlocked", r.department_count, fmtNumber)
                : t("common.delete"),
              perm: "sa_department_types.delete", tone: "danger",
              disabled: r.department_count > 0, onClick: () => setDeleting(r),
            },
          ]}
        />
      ),
    },
  ];

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={title}
        actions={(
          <>
            <Button
              tone="secondary" perm="sa_department_types.create"
              onClick={() => setEditingGroup("new")}
            >
              {t("dtype.addGroup")}
            </Button>
            <Button perm="sa_department_types.create" onClick={() => setEditing("new")}>
              {t("dtype.add")}
            </Button>
          </>
        )}
      />
      <Section>
        <p className={styles.intro}>{t("dtype.intro")}</p>
        {list.isLoading && <PageSkeleton header={false} />}
        {list.isError && (
          <ErrorState
            message={apiErrorMessage(list.error, t("dtype.loadFailed"))}
            onRetry={() => { void list.refetch(); }}
          />
        )}
        {list.data && groupedTypes(types, groups, { keepEmpty: true }).map((g, i, all) => (
          <div key={g.group.key} className={styles.group}>
            <div className={styles.groupHead}>
              <div>
                <h3 className={styles.groupTitle}>{groupName(g.group)}</h3>
                {g.group.example && (
                  <p className={styles.example}>{groupExample(g.group)}</p>
                )}
              </div>
              <RowActions
                title={groupName(g.group)}
                actions={[
                  {
                    label: t("dtype.renameGroup"), perm: "sa_department_types.update",
                    onClick: () => setEditingGroup(g.group),
                  },
                  {
                    label: t("dtype.moveUp"), perm: "sa_department_types.update",
                    disabled: i === 0 || movingGroup,
                    onClick: () => { void moveGroup(g.group, -1); },
                  },
                  {
                    label: t("dtype.moveDown"), perm: "sa_department_types.update",
                    disabled: i === all.length - 1 || movingGroup,
                    onClick: () => { void moveGroup(g.group, 1); },
                  },
                  {
                    label: t("common.delete"), perm: "sa_department_types.delete", tone: "danger",
                    disabled: g.group.type_count > 0, onClick: () => setDeletingGroup(g.group),
                  },
                ]}
              />
            </div>
            <DataTable
              columns={columns} rows={g.types} rowKey={(r) => r.id}
              emptyTitle={t("dtype.none")}
              onRowClick={canEdit ? (r) => setEditing(r) : undefined}
              rowLabel={(r) => t("common.openNamed", { name: typeName(r.key, types) })}
            />
          </div>
        ))}
      </Section>
      {editingGroup != null && (
        <GroupModal
          row={editingGroup === "new" ? null : editingGroup}
          onClose={() => setEditingGroup(null)}
          onSaved={() => { setEditingGroup(null); refresh(); }}
        />
      )}
      <ConfirmDialog
        open={deletingGroup != null}
        title={t("dtype.groupDeleteTitle", { name: deletingGroup ? groupName(deletingGroup) : "" })}
        message={t("dtype.groupDeleteBody")}
        confirmLabel={t("common.delete")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void doDeleteGroup(); }}
        onCancel={() => setDeletingGroup(null)}
      />
      {editing != null && (
        <TypeModal
          row={editing === "new" ? null : editing}
          groups={groups}
          bookLines={list.data?.book_lines ?? []}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); refresh(); }}
        />
      )}
      <ConfirmDialog
        open={deleting != null}
        title={t("dtype.deleteTitle", { name: deleting ? typeName(deleting.key, types) : "" })}
        message={t("dtype.deleteBody")}
        confirmLabel={t("common.delete")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void doDelete(); }}
        onCancel={() => setDeleting(null)}
      />
    </PageShell>
  );
}

function GroupModal({ row, onClose, onSaved }: {
  row: GroupRow | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  // The stored name, never its translation: what is saved here is
  // what every store reads (a Spanish label saved back would rename
  // the group for everyone).
  const [name, setName] = useState(row ? row.name : "");
  const [example, setExample] = useState(row ? row.example : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTried(true);
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      if (row) {
        await api(`/api/v2/superadmin/department-type-groups/${row.id}`, {
          method: "PUT", json: { name: name.trim(), example: example.trim() },
        });
      } else {
        await api("/api/v2/superadmin/department-type-groups", {
          method: "POST", json: { name: name.trim(), example: example.trim() },
        });
      }
      toast({ message: t("dtype.groupSaved", { name: name.trim() }), tone: "success" });
      onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("dtype.groupSaveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={row ? t("dtype.renameGroup") : t("dtype.addGroup")}>
      <form onSubmit={onSubmit} className={styles.form} noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <Field
          label={t("common.name")} required
          hint={row ? t("dtype.groupRenameHint") : t("dtype.groupNewHint")}
          error={tried && !name.trim() ? t("dtype.groupNameNeeded") : undefined}
        >
          <Input value={name} maxLength={60} autoFocus disabled={busy}
            onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label={t("dtype.example")} hint={t("dtype.exampleHint")}>
          <Input value={example} maxLength={120} disabled={busy}
            onChange={(e) => setExample(e.target.value)} />
        </Field>
        <ModalActions>
          <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy}>
            {busy ? t("common.saving") : t("common.save")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

// A Daily book line's name on the type form. Two built-in lines carry
// a word that only reads well inside their group on the sheet.
const LINE_WORD: Record<string, MessageKey> = {
  merchandise: "dtype.line.taxSplit",
  fuel_amount: "sb.fuel_sales",
  paid_out_purchases: "sb.paid_out",
};

function bookLineLabel(key: string): string {
  const word = LINE_WORD[key] ?? (`sb.${key}` as MessageKey);
  const said = t(word);
  return said === word ? key : said;
}

// The four rules, each with what it does in plain words.
const RULES: { key: "allowTax" | "inventory" | "negative" | "margin"; label: MessageKey; hint: MessageKey }[] = [
  { key: "allowTax", label: "dtype.allowTax", hint: "dtype.allowTaxHint" },
  { key: "inventory", label: "dtype.defaultInventory", hint: "dtype.defaultInventoryHint" },
  { key: "negative", label: "dtype.allowNegative", hint: "dtype.allowNegativeHint" },
  { key: "margin", label: "dtype.enableMargin", hint: "dtype.enableMarginHint" },
];

function TypeModal({ row, groups, bookLines, onClose, onSaved }: {
  row: TypeRow | null;
  groups: GroupRow[];
  bookLines: string[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  // The stored name, never its translation (see GroupModal).
  const [name, setName] = useState(row ? row.name : "");
  const [group, setGroup] = useState<string>(row?.group_key ?? groups[0]?.key ?? "");
  const [mode, setMode] = useState<RevenueMode>(row?.revenue_mode ?? "full_sale");
  const [commission, setCommission] = useState(
    row?.commission_rate != null ? ratePercentText(row.commission_rate) : "",
  );
  const [allowTax, setAllowTax] = useState(row?.allow_tax ?? true);
  const [inventory, setInventory] = useState(row?.default_track_inventory ?? false);
  const [negative, setNegative] = useState(row?.allow_negative_sales ?? false);
  const [margin, setMargin] = useState(row?.enable_margin ?? false);
  const [side, setSide] = useState<"in" | "out">(row?.book_side ?? "in");
  // "" = the store's own line for the type.
  const [bookLine, setBookLine] = useState<string>(row?.book_line ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  // What a save would change in the stores, while the confirm is up.
  const [reach, setReach] = useState<TypeChanges | null>(null);
  const modeHint = MODES.find((m) => m.key === mode)?.hint;

  function body() {
    const pct = commission.trim() === "" ? null : Number(commission.trim());
    return {
      name: name.trim(), group_key: group, revenue_mode: mode,
      commission_rate: mode === "commission_only" && pct != null ? Number((pct / 100).toFixed(6)) : (row ? 0 : null),
      allow_tax: allowTax, default_track_inventory: inventory,
      allow_negative_sales: negative, enable_margin: margin,
      book_side: side,
      book_line: bookLine,
    };
  }

  async function write() {
    setBusy(true);
    setError(null);
    try {
      if (row) {
        await api(`/api/v2/superadmin/department-types/${row.id}`, { method: "PUT", json: body() });
      } else {
        await api("/api/v2/superadmin/department-types", { method: "POST", json: body() });
      }
      toast({ message: t("dtype.saved", { name: name.trim() }), tone: "success" });
      setReach(null);
      onSaved();
    } catch (err) {
      setReach(null);
      setError(apiErrorMessage(err, t("dtype.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setTried(true);
    if (!name.trim()) return;
    const pct = commission.trim() === "" ? null : Number(commission.trim());
    if (pct != null && (Number.isNaN(pct) || pct < 0 || pct > 100)) {
      setError(t("dtype.commissionInvalid"));
      return;
    }
    // A rule turned off reaches every store's departments of the
    // type (tax, negative sales or the margin comes off them): ask
    // first, naming how many, before anything is saved.
    const turnedOff = row != null && (
      (row.allow_tax && !allowTax)
      || (row.allow_negative_sales && !negative)
      || (row.enable_margin && !margin)
    );
    if (row && turnedOff) {
      setBusy(true);
      setError(null);
      try {
        const qs = new URLSearchParams({
          allow_tax: String(allowTax),
          allow_negative_sales: String(negative),
          enable_margin: String(margin),
        });
        const found = await api<TypeChanges>(
          `/api/v2/superadmin/department-types/${row.id}/changes?${qs}`,
        );
        if (found.departments > 0) {
          setReach(found);
          return;
        }
      } catch (err) {
        setError(apiErrorMessage(err, t("dtype.reachFailed")));
        return;
      } finally {
        setBusy(false);
      }
    }
    await write();
  }

  return (
    <Modal open onClose={onClose} title={row ? t("dtype.editTitle") : t("dtype.add")}>
      <form onSubmit={onSubmit} className={styles.form} noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <Field
          label={t("common.name")} required
          error={tried && !name.trim() ? t("dtype.nameNeeded") : undefined}
        >
          <Input value={name} maxLength={60} autoFocus disabled={busy}
            onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label={t("dtype.group")} hint={t("dtype.groupHint")}>
          <Select value={group} disabled={busy}
            onChange={(e) => setGroup(e.target.value)}>
            {groups.map((g) => <option key={g.key} value={g.key}>{groupName(g)}</option>)}
          </Select>
        </Field>
        <Field label={t("dtype.revenue")} hint={modeHint ? t(modeHint) : undefined}>
          <Select value={mode} disabled={busy}
            onChange={(e) => setMode(e.target.value as RevenueMode)}>
            {MODES.map((m) => <option key={m.key} value={m.key}>{t(m.label)}</option>)}
          </Select>
        </Field>
        <Field label={t("dtype.line")} hint={t("dtype.lineHint")}>
          <Select value={bookLine} disabled={busy} aria-label={t("dtype.line")}
            onChange={(e) => setBookLine(e.target.value)}>
            <option value="">{t("dtype.line.own")}</option>
            {bookLines.map((key) => (
              <option key={key} value={key}>{bookLineLabel(key)}</option>
            ))}
          </Select>
        </Field>
        {bookLine === "" && (
        <Field label={t("dtype.side")} hint={t("dtype.sideHint")}>
          <Select value={side} disabled={busy}
            onChange={(e) => setSide(e.target.value as "in" | "out")}>
            <option value="in">{t("dtype.side.in")}</option>
            <option value="out">{t("dtype.side.out")}</option>
          </Select>
        </Field>
        )}
        {/* Money paid out keeps no commission. */}
        {mode === "commission_only" && side !== "out" && (
          <Field label={t("dtype.commission")} hint={t("dtype.commissionHint")}>
            <Input value={commission} inputMode="decimal" maxLength={8} disabled={busy}
              className="ds-mono" onChange={(e) => setCommission(e.target.value)} />
          </Field>
        )}
        <div className={styles.checks}>
          {RULES.map((rule) => {
            const [checked, set] = {
              allowTax: [allowTax, setAllowTax],
              inventory: [inventory, setInventory],
              negative: [negative, setNegative],
              margin: [margin, setMargin],
            }[rule.key] as [boolean, (v: boolean) => void];
            return (
              <div key={rule.key}>
                <Checkbox checked={checked} onChange={set} disabled={busy}>
                  {t(rule.label)}
                </Checkbox>
                <p className={styles.checkHint}>{t(rule.hint)}</p>
              </div>
            );
          })}
        </div>
        {row && row.active_department_count > 0 && (
          <p className={styles.intro}>
            {t("dtype.rulesReach", { count: fmtNumber(row.active_department_count) })}
          </p>
        )}
        <ModalActions>
          <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy}>
            {busy ? t("common.saving") : t("common.save")}
          </Button>
        </ModalActions>
      </form>
      <ConfirmDialog
        open={reach != null}
        title={t("dtype.reachTitle")}
        message={(
          <>
            <p className={styles.intro}>{t("dtype.reachBody")}</p>
            <ul className={styles.reachList}>
              <li>{t("dtype.reachDepts", { count: fmtNumber(reach?.departments ?? 0) })}</li>
              <li>{t("dtype.reachStores", { count: fmtNumber(reach?.stores ?? 0) })}</li>
            </ul>
          </>
        )}
        confirmLabel={t("dtype.reachConfirm")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void write(); }}
        onCancel={() => setReach(null)}
      />
    </Modal>
  );
}
