import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { fmtNumber } from "../lib/formatters";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import {
  isStartingType, parseRatePercent, ratePercentText, typeName, type MoneyWay,
} from "../lib/departmentTypes";
import type { components } from "../api/openapi";
import {
  Alert, Button, Checkbox, ChoiceCards, ConfirmDialog, DataTable, ErrorState, Field,
  Input, Modal, ModalActions, PageHeader, PageShell, PageSkeleton, RowActions,
  Section, useToast, type DataColumn,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { navWord } from "../i18n/navWords";
import { t, tn, useT } from "../i18n";
import styles from "./SuperadminDepartmentTypes.module.css";

// /superadmin/department-types — what a store's department starts
// with, by its name (owner, 2026-12-10: one list for every store). The
// page says the three things a person can act on, in the words of the
// store's own form (owner, 2026-12-23: "isko simple karna ha"): the
// name, In or Out, and the commission a new department starts with.
// The accounting rules behind a type (how its sales count, tax, its
// Daily book line) are set from those two answers and stay as they
// were on a type that has them.

type TypeRow = components["schemas"]["DepartmentTypeRow"];
type TypeList = components["schemas"]["DepartmentTypeListResponse"];
type TypeBody = components["schemas"]["DepartmentTypeWriteRequest"];

const KEY = ["superadmin", "department-types"] as const;

/** A type may start its departments with a commission. */
const hasCommission = (r: TypeRow) => (
  r.revenue_mode === "commission_only" && r.takes_commission
);

/** What a store keeps of such a department's money. */
function keepsText(r: TypeRow): string {
  if (r.book_side === "out") return "—";
  if (r.commission_rate != null) return `${ratePercentText(r.commission_rate)}%`;
  if (r.revenue_mode === "full_sale") return t("dtype.keeps.all");
  return hasCommission(r) ? t("dtype.keeps.ask") : t("dtype.keeps.none");
}

/** "Misc" is both: goods, and a coupon or a bottle refund. */
function wayText(r: TypeRow): string {
  if (r.book_side === "out") return t("dept.way.outShort");
  return r.allow_negative_sales ? t("dept.colWay") : t("dept.way.inShort");
}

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
  const types = list.data?.types ?? [];
  const canEdit = canDo("sa_department_types.update");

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
    {
      key: "way", header: t("dept.colWay"), label: t("dept.colWay"),
      render: wayText,
    },
    {
      key: "keeps", header: t("dtype.keeps"), label: t("dtype.keeps"),
      render: keepsText,
    },
    {
      key: "used", header: t("dtype.used"), label: t("dtype.used"), align: "right",
      // Departments stores still use; Delete counts deleted ones too.
      render: (r) => <span className="ds-mono">{fmtNumber(r.active_department_count)}</span>,
    },
    {
      key: "actions", header: "", label: "", align: "right",
      // The row opens Edit (UI-STANDARDS §7). A starting type is what a
      // name falls back on, so only one made here can be deleted, and
      // not while any department, deleted ones too, has it.
      render: (r) => (isStartingType(r.key) ? null : (
        <RowActions
          title={typeName(r.key, types)}
          actions={[{
            label: r.department_count > 0
              ? tn("dtype.deleteBlocked", r.department_count, fmtNumber)
              : t("common.delete"),
            perm: "sa_department_types.delete", tone: "danger",
            disabled: r.department_count > 0, onClick: () => setDeleting(r),
          }]}
        />
      )),
    },
  ];

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={navWord("Department types")}
        tip={t("dtype.intro")}
        actions={(
          <Button perm="sa_department_types.create" onClick={() => setEditing("new")}>
            {t("dtype.add")}
          </Button>
        )}
      />
      <Section>
        {list.isLoading && <PageSkeleton header={false} />}
        {list.isError && (
          <ErrorState
            message={apiErrorMessage(list.error, t("dtype.loadFailed"))}
            onRetry={() => { void list.refetch(); }}
          />
        )}
        {list.data && (
          <DataTable
            columns={columns} rows={types} rowKey={(r) => r.id}
            emptyTitle={t("dtype.none")}
            onRowClick={canEdit ? (r) => setEditing(r) : undefined}
            rowLabel={(r) => t("common.openNamed", { name: typeName(r.key, types) })}
          />
        )}
      </Section>
      {editing != null && (
        <TypeModal
          row={editing === "new" ? null : editing}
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

/** The rules a new type gets from the two answers. */
function rulesOf(way: MoneyWay, rate: number | null): Partial<TypeBody> {
  const passes = way === "in" && rate === 0;
  return {
    group_key: passes ? "services" : "merchandise",
    revenue_mode: way === "out" || rate === null ? "full_sale"
      : passes ? "pass_through" : "commission_only",
    commission_rate: way === "in" && rate ? rate : null,
    allow_tax: way === "in" && !passes,
    default_track_inventory: false,
    allow_negative_sales: way === "out",
    enable_margin: false,
    book_side: way,
    book_line: "",
  };
}

function TypeModal({ row, onClose, onSaved }: {
  row: TypeRow | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  // The stored name, never its translation: what is saved here is what
  // every store reads.
  const [name, setName] = useState(row ? row.name : "");
  const [way, setWay] = useState<MoneyWay>("in");
  const [keeps, setKeeps] = useState(row?.commission_rate != null);
  const [percent, setPercent] = useState(
    row?.commission_rate != null ? ratePercentText(row.commission_rate) : "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  // In or Out is said once: changing it later would move the money of
  // every store that has such a department.
  const mayKeep = row ? hasCommission(row) : way === "in";
  const rate = mayKeep && keeps ? parseRatePercent(percent) : null;
  const badRate = mayKeep && keeps && (rate == null || Number.isNaN(rate));

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setTried(true);
    if (!name.trim() || badRate) return;
    setBusy(true);
    setError(null);
    try {
      if (row) {
        await api(`/api/v2/superadmin/department-types/${row.id}`, {
          method: "PUT",
          json: {
            name: name.trim(),
            // 0 = a new department starts with none.
            ...(mayKeep && { commission_rate: rate ?? 0 }),
          },
        });
      } else {
        await api("/api/v2/superadmin/department-types", {
          method: "POST", json: { name: name.trim(), ...rulesOf(way, rate) },
        });
      }
      toast({ message: t("dtype.saved", { name: name.trim() }), tone: "success" });
      onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("dtype.saveFailed")));
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={row ? t("dtype.editTitle") : t("dtype.add")}>
      <form onSubmit={onSubmit} className={styles.form} noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <Field
          label={t("common.name")} required
          hint={row ? undefined : t("dtype.nameHint")}
          error={tried && !name.trim() ? t("dtype.nameNeeded") : undefined}
        >
          <Input value={name} maxLength={60} autoFocus disabled={busy}
            onChange={(e) => setName(e.target.value)} />
        </Field>
        {row ? (
          <p className={styles.way}>
            <span className="ds-muted">{t("dtype.money")}</span> {wayText(row)}
          </p>
        ) : (
          <ChoiceCards<MoneyWay>
            label={t("dept.way.label")} value={way} disabled={busy}
            onChange={(next) => { setWay(next); setKeeps(false); setPercent(""); }}
            options={[
              { value: "in", label: t("dept.way.in"), example: t("dept.way.inEx") },
              { value: "out", label: t("dept.way.out"), example: t("dept.way.outEx") },
            ]}
          />
        )}
        {mayKeep && (
          <div className={styles.commission}>
            <Checkbox checked={keeps} onChange={setKeeps} disabled={busy}>
              {t("dtype.keepsCommission")}
            </Checkbox>
            {keeps && (
              <Field
                label={t("dtype.commission")} required
                tip={t("dtype.commissionHint")}
                error={tried && badRate ? t("dtype.commissionInvalid") : undefined}
              >
                <Input value={percent} inputMode="decimal" maxLength={8} disabled={busy}
                  className={styles.percent} onChange={(e) => setPercent(e.target.value)} />
              </Field>
            )}
          </div>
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
