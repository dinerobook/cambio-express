import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { fmtNumber } from "../lib/formatters";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import {
  groupedTypes, ratePercentText, typeName, TYPE_GROUP_ORDER, type TypeGroupKey,
} from "../lib/departmentTypes";
import type { components } from "../api/openapi";
import {
  Alert, Button, Checkbox, ConfirmDialog, DataTable, ErrorState, Field, Input,
  Modal, ModalActions, PageHeader, PageShell, PageSkeleton, Pill, RowActions,
  Section, Select, useToast, type DataColumn,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { navWord } from "../i18n/navWords";
import { t, useT, type MessageKey } from "../i18n";
import styles from "./SuperadminDepartmentTypes.module.css";

// /superadmin/department-types — the retail department types every
// store picks from, each with its rules (owner, 2026-12-10: "Super
// Admin creates and manages Department Types from a UI screen … no
// hardcoded enums"; "Sirf superadmin, sab stores ke liye").

type TypeRow = components["schemas"]["DepartmentTypeRow"];
type TypeList = components["schemas"]["DepartmentTypeListResponse"];
type RevenueMode = TypeRow["revenue_mode"];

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
  const [busy, setBusy] = useState(false);
  const title = navWord("Department types");
  const types = list.data?.types ?? [];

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
      render: (r) => <span className="ds-mono">{fmtNumber(r.department_count)}</span>,
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (r) => (
        <RowActions
          title={typeName(r.key, types)}
          actions={[
            { label: t("common.edit"), perm: "sa_department_types.update", onClick: () => setEditing(r) },
            {
              label: t("common.delete"), perm: "sa_department_types.delete", tone: "danger",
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
          <Button perm="sa_department_types.create" onClick={() => setEditing("new")}>
            {t("dtype.add")}
          </Button>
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
        {list.data && groupedTypes(types).map((g) => (
          <div key={g.key} className={styles.group}>
            <h3 className={styles.groupTitle}>{t(g.label)}</h3>
            <DataTable columns={columns} rows={g.types} rowKey={(r) => r.id} emptyTitle={t("dtype.none")} />
          </div>
        ))}
      </Section>
      {editing != null && (
        <TypeModal
          row={editing === "new" ? null : editing}
          types={types}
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

function TypeModal({ row, types, onClose, onSaved }: {
  row: TypeRow | null;
  types: TypeRow[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  const [name, setName] = useState(row ? typeName(row.key, types) : "");
  const [group, setGroup] = useState<TypeGroupKey>(row?.group_key ?? "merchandise");
  const [mode, setMode] = useState<RevenueMode>(row?.revenue_mode ?? "full_sale");
  const [commission, setCommission] = useState(
    row?.commission_rate != null ? ratePercentText(row.commission_rate) : "",
  );
  const [allowTax, setAllowTax] = useState(row?.allow_tax ?? true);
  const [inventory, setInventory] = useState(row?.default_track_inventory ?? false);
  const [negative, setNegative] = useState(row?.allow_negative_sales ?? false);
  const [margin, setMargin] = useState(row?.enable_margin ?? false);
  const [side, setSide] = useState<"in" | "out">(row?.book_side ?? "in");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  const modeHint = MODES.find((m) => m.key === mode)?.hint;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTried(true);
    if (!name.trim()) return;
    const pct = commission.trim() === "" ? null : Number(commission.trim());
    if (pct != null && (Number.isNaN(pct) || pct < 0 || pct > 100)) {
      setError(t("dtype.commissionInvalid"));
      return;
    }
    setBusy(true);
    setError(null);
    const body = {
      name: name.trim(), group_key: group, revenue_mode: mode,
      commission_rate: mode === "commission_only" && pct != null ? Number((pct / 100).toFixed(6)) : (row ? 0 : null),
      allow_tax: allowTax, default_track_inventory: inventory,
      allow_negative_sales: negative, enable_margin: margin,
      book_side: side,
    };
    try {
      if (row) {
        await api(`/api/v2/superadmin/department-types/${row.id}`, { method: "PUT", json: body });
      } else {
        await api("/api/v2/superadmin/department-types", { method: "POST", json: body });
      }
      toast({ message: t("dtype.saved", { name: name.trim() }), tone: "success" });
      onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("dtype.saveFailed")));
    } finally {
      setBusy(false);
    }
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
            onChange={(e) => setGroup(e.target.value as TypeGroupKey)}>
            {TYPE_GROUP_ORDER.map((g) => <option key={g.key} value={g.key}>{t(g.label)}</option>)}
          </Select>
        </Field>
        <Field label={t("dtype.revenue")} hint={modeHint ? t(modeHint) : undefined}>
          <Select value={mode} disabled={busy}
            onChange={(e) => setMode(e.target.value as RevenueMode)}>
            {MODES.map((m) => <option key={m.key} value={m.key}>{t(m.label)}</option>)}
          </Select>
        </Field>
        <Field label={t("dtype.side")} hint={t("dtype.sideHint")}>
          <Select value={side} disabled={busy}
            onChange={(e) => setSide(e.target.value as "in" | "out")}>
            <option value="in">{t("dtype.side.in")}</option>
            <option value="out">{t("dtype.side.out")}</option>
          </Select>
        </Field>
        {mode === "commission_only" && (
          <Field label={t("dtype.commission")} hint={t("dtype.commissionHint")}>
            <Input value={commission} inputMode="decimal" maxLength={8} disabled={busy}
              className="ds-mono" onChange={(e) => setCommission(e.target.value)} />
          </Field>
        )}
        <div className={styles.checks}>
          <Checkbox checked={allowTax} onChange={setAllowTax} disabled={busy}>
            {t("dtype.allowTax")}
          </Checkbox>
          <Checkbox checked={inventory} onChange={setInventory} disabled={busy}>
            {t("dtype.defaultInventory")}
          </Checkbox>
          <Checkbox checked={negative} onChange={setNegative} disabled={busy}>
            {t("dtype.allowNegative")}
          </Checkbox>
          <Checkbox checked={margin} onChange={setMargin} disabled={busy}>
            {t("dtype.enableMargin")}
          </Checkbox>
        </div>
        {row && row.department_count > 0 && (
          <p className={styles.intro}>
            {t("dtype.rulesReach", { count: fmtNumber(row.department_count) })}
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
    </Modal>
  );
}
