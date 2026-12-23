import { useMemo, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  createDepartment, deleteDepartment, updateDepartment, useDepartments,
  useDepartmentTypes, useMissingDepartmentNumbers, type Department,
  type DepartmentType, type DepartmentTypeInfo, type MissingDepartmentNumber,
} from "../api/dayclose";
import { useSessionStatus } from "../api/account";
import { BELL_QUERY_KEY } from "../api/bell";
import { useStoreBookAccounts } from "../api/storebook";
import { ApiError, apiErrorMessage } from "../lib/api";
import { canDo } from "../lib/access";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { formatDate } from "../lib/datetime";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import {
  Alert, Button, Checkbox, ConfirmDialog, DataTable, Disclosure, EmptyState,
  ErrorState, Field, InfoTip, Input, Loading, Modal, ModalActions, RowActions, Section,
  Select, useToast,
  type DataColumn,
} from "./ui";
import styles from "./DepartmentsManager.module.css";
import { DepartmentImportModal } from "./DepartmentImportModal";
import DepartmentBookLine, { type BookLineChoice } from "./DepartmentBookLine";
import { REGISTER_DAY_FLAG } from "./navConfig";
import { DepartmentTypeOptions } from "./DepartmentTypeOptions";
import { LINE_NEW, LINE_TYPE, typePlace } from "../lib/storeBookLines";
import { ratePercentText, typeHint, typeName } from "../lib/departmentTypes";
import { t, tn, useT } from "../i18n";

// The store's department setup (Account → Departments, the one place
// departments are set up; owner, 2026-11-19). Modelled on
// Modisoft's Setup → Departments: each department has the register's
// department number ("POS no"), a type (what kind of sales it holds —
// the daily paperwork reads it), taxable, a minimum buyer age and a
// NACS product code. The register number is the register-import
// mapping itself, so setting it here is what tells the import which
// department a sale belongs to.

// Add (and import), Edit and Delete are three boxes (owner,
// 2026-12-10). A store's Admin has Add and Edit; Delete only once the
// platform gives it, from the store page's Admin role.
const ADD_PERM = "departments.create";
const EDIT_PERM = "departments.update";
const DELETE_PERM = "departments.delete";
// Saying where its sales go is a change of the Chart of accounts.
const LINE_PERM = "chart_of_accounts.update";

const POS_CODE = /^[0-9A-Za-z]{1,20}$/;
const NACS_CODE = /^[0-9A-Za-z]{0,10}$/;

/** "4, 104" → ["4", "104"]; commas or spaces separate, blanks drop. */
function parsePosCodes(text: string): string[] {
  const out: string[] = [];
  for (const part of text.split(/[\s,]+/)) {
    const code = part.trim();
    if (code && !out.includes(code)) out.push(code);
  }
  return out;
}

function posSortValue(d: Department): number {
  const first = d.pos_codes.find((c) => /^\d+$/.test(c));
  return first == null ? Number.POSITIVE_INFINITY : Number(first);
}

type SortKey = "pos" | "name" | "type";

export default function DepartmentsManager() {
  useT(); // re-render on a language switch
  const departments = useDepartments();
  const types = useDepartmentTypes().data?.types;
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const [adding, setAdding] = useState(false);
  // "Set up" on a number the register sold under: the form opens with
  // the number and the register's own name for it.
  const [prefill, setPrefill] = useState<MissingDepartmentNumber | null>(null);
  const [editing, setEditing] = useState<Department | null>(null);
  const [importing, setImporting] = useState(false);
  const [deleting, setDeleting] = useState<Department | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState<"" | DepartmentType>("");
  const [sort, setSort] = useState<{ key: SortKey; direction: "asc" | "desc" }>(
    { key: "name", direction: "asc" },
  );
  const canEdit = canDo(EDIT_PERM);
  const canAdd = canDo(ADD_PERM);
  const missing = useMissingDepartmentNumbers(canAdd).data?.numbers ?? [];
  const all = departments.data?.departments;

  const rows = useMemo(() => {
    if (!all) return undefined;
    const q = query.trim().toLowerCase();
    const filtered = all.filter((d) => {
      if (typeFilter && d.department_type !== typeFilter) return false;
      if (!q) return true;
      return (
        d.name.toLowerCase().includes(q)
        || d.parent_name.toLowerCase().includes(q)
        || d.pos_codes.some((c) => c.toLowerCase().includes(q))
        || typeName(d.department_type, types).toLowerCase().includes(q)
      );
    });
    const dir = sort.direction === "asc" ? 1 : -1;
    return [...filtered].sort((a, b) => {
      let cmp = 0;
      if (sort.key === "pos") cmp = posSortValue(a) - posSortValue(b);
      else if (sort.key === "type") {
        cmp = typeName(a.department_type, types).localeCompare(typeName(b.department_type, types));
      }
      if (cmp === 0 || Number.isNaN(cmp)) cmp = a.name.localeCompare(b.name);
      return cmp * dir;
    });
  }, [all, query, typeFilter, sort, types]);

  /** A department's number, type or tax moves money on the Daily book
   *  and its Chart of accounts, and settles (or raises) the bell's
   *  "numbers with no department": all of them fetch again now, not
   *  when their cache runs out. */
  function refresh() {
    void qc.invalidateQueries({ queryKey: ["dayclose"] });
    void qc.invalidateQueries({ queryKey: ["storebook"] });
    void qc.invalidateQueries({ queryKey: BELL_QUERY_KEY });
  }

  async function onDelete() {
    if (deleting == null) return;
    setDeleteBusy(true);
    try {
      await deleteDepartment(deleting.id);
      toast({ message: t("dept.deleted", { name: deleting.name }), tone: "success" });
      setDeleting(null);
      refresh();
    } catch (err) {
      toastApiError(err, t("dept.deleteFailed"));
    } finally {
      setDeleteBusy(false);
    }
  }

  const columns: DataColumn<Department>[] = [
    {
      key: "pos", header: t("dept.colPos"), label: t("dept.colPos"), sortKey: "pos",
      render: (d) => (d.pos_codes.length
        ? <span className={styles.code}>{d.pos_codes.join(", ")}</span>
        : <span className="ds-muted">—</span>),
    },
    {
      key: "name", header: t("dept.colDepartment"), label: t("dept.colDepartment"), sortKey: "name",
      render: (d) => (
        <span className={styles.nameCell}>
          <span>{d.name}</span>
          {d.parent_name && (
            <span className={styles.sub}>{t("dept.underParent", { name: d.parent_name })}</span>
          )}
        </span>
      ),
    },
    {
      key: "type", header: t("dept.colType"), label: t("dept.colType"), sortKey: "type",
      render: (d) => typeName(d.department_type, types),
    },
    {
      key: "tax", header: t("dept.colTax"), label: t("dept.colTax"),
      render: (d) => (d.is_taxable
        ? (d.tax_rate != null
          ? t("dept.taxableAt", { rate: ratePercentText(d.tax_rate) })
          : t("dept.taxable"))
        : t("dept.nonTaxable")),
    },
    {
      key: "age", header: t("dept.colAge"), label: t("dept.colAge"),
      render: (d) => (d.min_age
        ? t("dept.agePlus", { age: String(d.min_age) })
        : <span className="ds-muted">—</span>),
    },
    {
      key: "nacs", header: t("dept.colNacs"), label: t("dept.colNacs"),
      render: (d) => (d.nacs_code
        ? <span className={styles.code}>{d.nacs_code}</span>
        : <span className="ds-muted">—</span>),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      // The row opens the department (UI-STANDARDS §7: one way to
      // open a row); the menu holds only the other jobs.
      render: (d) => (
        <RowActions
          title={d.name}
          actions={[
            {
              label: t("common.delete"),
              perm: DELETE_PERM,
              tone: "danger",
              onClick: () => setDeleting(d),
            },
          ]}
        />
      ),
    },
  ];

  const empty = all != null && all.length === 0;

  return (
    <Section
      actions={
        <div className={styles.actions}>
          <Button
            size="sm" tone="secondary" perm={ADD_PERM}
            onClick={() => setImporting(true)}
          >
            {t("deptImport.open")}
          </Button>
          <Button size="sm" perm={ADD_PERM} onClick={() => setAdding(true)}>
            {t("dept.add")}
          </Button>
        </div>
      }
    >
      {missing.length > 0 && (
        <MissingNumbers
          numbers={missing}
          onSetUp={(m) => { setPrefill(m); setAdding(true); }}
        />
      )}
      {departments.isLoading && <Loading />}
      {departments.isError && (
        <ErrorState
          message={t("dept.loadFailed")}
          onRetry={() => { void departments.refetch(); }}
        />
      )}
      {/* No ready-made list to pick from (owner, 2026-12-16): a new
          store adds its own departments or imports them. */}
      {empty && (
        <EmptyState
          title={t("dept.empty")}
          body={t("dept.emptyBody")}
          cta={
            <div className={styles.actions}>
              <Button size="lg" perm={ADD_PERM} onClick={() => setAdding(true)}>
                {t("dept.add")}
              </Button>
              <Button
                size="lg" tone="secondary" perm={ADD_PERM}
                onClick={() => setImporting(true)}
              >
                {t("deptImport.open")}
              </Button>
            </div>
          }
        />
      )}
      {all != null && !empty && (
        <>
          <div className="ds-filter-bar">
            <Input
              type="search"
              value={query}
              aria-label={t("dept.search")}
              placeholder={t("dept.searchPlaceholder")}
              onChange={(e) => setQuery(e.target.value)}
            />
            <Select
              aria-label={t("dept.typeFilter")}
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value as "" | DepartmentType)}
            >
              <option value="">{t("dept.allTypes")}</option>
              <DepartmentTypeOptions />
            </Select>
            <span className={`ds-filter-bar__end ${styles.count}`}>
              {tn("dept.count", rows?.length ?? 0, fmtNumber)}
            </span>
          </div>
          <DataTable
            columns={columns}
            rows={rows}
            rowKey={(d) => d.id}
            onRowClick={canEdit ? (d) => setEditing(d) : undefined}
            rowLabel={(d) => t("common.openNamed", { name: d.name })}
            emptyTitle={t("dept.noMatch")}
            emptyBody={t("dept.noMatchBody")}
            sort={{
              key: sort.key,
              direction: sort.direction,
              onSort: (key, direction) => setSort({ key: key as SortKey, direction }),
            }}
          />
        </>
      )}
      <DepartmentModal
        open={adding || editing != null}
        existing={editing}
        prefill={editing ? null : prefill}
        departments={all ?? []}
        onClose={() => { setAdding(false); setEditing(null); setPrefill(null); }}
        onDone={() => {
          setAdding(false); setEditing(null); setPrefill(null); refresh();
        }}
      />
      <DepartmentImportModal
        open={importing}
        onClose={() => setImporting(false)}
        onDone={() => { setImporting(false); refresh(); }}
      />
      <ConfirmDialog
        open={deleting != null}
        title={t("dept.deleteTitle", { name: deleting?.name ?? "" })}
        message={t("dept.deleteBody")}
        confirmLabel={t("common.delete")}
        confirmTone="danger"
        busy={deleteBusy}
        onConfirm={() => { void onDelete(); }}
        onCancel={() => setDeleting(null)}
      />
    </Section>
  );
}

/** The numbers the register sold under that no department holds,
 *  each with "Set up" (owner, 2026-12-10: a store adds a service later
 *  without a phone call; the bell counts them, this lists them). */
function MissingNumbers({ numbers, onSetUp }: {
  numbers: MissingDepartmentNumber[];
  onSetUp: (m: MissingDepartmentNumber) => void;
}) {
  useT(); // re-render on a language switch
  return (
    <div className={styles.missing} role="region" aria-label={t("dept.missing.title")}>
      <div className={styles.missingHead}>
        <strong>{t("dept.missing.title")}</strong>
        <span className={styles.missingBody}>
          {t("dept.missing.body")}
          <InfoTip text={t("dept.missing.tip")} />
        </span>
      </div>
      <ul className={styles.missingRows}>
        {numbers.map((m) => (
          <li key={m.code} className={styles.missingRow}>
            <span className={styles.code}>{m.code}</span>
            <span className={styles.missingName}>
              {m.name || t("dept.missing.noName")}
            </span>
            <span className={styles.missingSold}>
              {t("dept.missing.sold", {
                amount: fmtMoney2(m.last_amount), day: formatDate(m.last_day),
              })}
            </span>
            <Button
              size="sm" perm={ADD_PERM}
              aria-label={t("dept.missing.setUpOf", { code: m.code })}
              onClick={() => onSetUp(m)}
            >
              {t("dept.missing.setUp")}
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function DepartmentModal({
  open, existing, prefill, departments, onClose, onDone,
}: {
  open: boolean;
  existing: Department | null;
  prefill: MissingDepartmentNumber | null;
  departments: Department[];
  onClose: () => void;
  onDone: () => void;
}) {
  useT(); // re-render on a language switch
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={existing ? t("dept.editTitle", { name: existing.name }) : t("dept.addTitle")}
    >
      {open && (
        // Keyed remount resets the form per open/target — prefill
        // via initializers, no state-sync effect needed.
        <DepartmentForm
          key={existing?.id ?? `new-${prefill?.code ?? ""}`}
          existing={existing}
          prefill={prefill}
          departments={departments}
          onClose={onClose}
          onDone={onDone}
        />
      )}
    </Modal>
  );
}

const AGE_CHOICES = ["", "18", "21"];

/** The typed percent as a stored fraction; null when the box is empty,
 *  NaN when it isn't a rate from 0 to 100. */
function parseRatePercent(text: string): number | null {
  const s = text.trim().replace(/%$/, "").trim();
  if (s === "") return null;
  if (!/^\d{1,3}(\.\d{1,4})?$|^\.\d{1,4}$/.test(s)) return Number.NaN;
  const pct = Number(s);
  if (!(pct >= 0 && pct <= 100)) return Number.NaN;
  return Number((pct / 100).toFixed(6));
}

/** Dollars a person typed ("12.50") as cents; "" is none, NaN is bad. */
function parseMoneyCents(text: string): number | null {
  const v = text.trim().replace(/[$,]/g, "");
  if (!v) return null;
  if (!/^\d+(\.\d{1,2})?$/.test(v)) return Number.NaN;
  return Math.round(Number(v) * 100);
}

function DepartmentForm({
  existing, prefill = null, departments, onClose, onDone,
}: {
  existing: Department | null;
  prefill?: MissingDepartmentNumber | null;
  departments: Department[];
  onClose: () => void;
  onDone: () => void;
}) {
  useT(); // re-render on a language switch
  const [name, setName] = useState(existing?.name ?? prefill?.name ?? "");
  const [posText, setPosText] = useState(
    existing?.pos_codes.join(", ") ?? prefill?.code ?? "",
  );
  // A number the register sold asks for its type: starting on
  // Merchandise put "Money Transfer" into store sales on a quick Save.
  const [type, setType] = useState<DepartmentType | "">(
    existing?.department_type ?? (prefill ? "" : "merchandise"),
  );
  const [typeError, setTypeError] = useState<string | null>(null);
  // The type's rules (owner, 2026-12-10): what the form offers follows
  // the superadmin's list. Until it loads, everything is offered.
  const typeList = useDepartmentTypes().data?.types;
  const rules: DepartmentTypeInfo | undefined = typeList?.find((x) => x.key === type);
  const allowTax = rules?.allow_tax ?? true;
  const allowNegative = rules?.allow_negative_sales ?? false;
  const allowMargin = rules?.enable_margin ?? false;
  const [trackInventory, setTrackInventory] = useState(existing?.track_inventory ?? true);
  const [negative, setNegative] = useState(existing?.is_negative_sales ?? false);
  const [ebt, setEbt] = useState(existing?.is_ebt ?? false);
  const [deli, setDeli] = useState(existing?.import_to_deli ?? false);
  const [ageTimed, setAgeTimed] = useState(existing?.age_time_restricted ?? false);
  const [marginText, setMarginText] = useState(
    existing?.retail_margin != null ? ratePercentText(existing.retail_margin) : "",
  );
  const [minRingText, setMinRingText] = useState(
    existing?.min_ring_cents != null ? (existing.min_ring_cents / 100).toFixed(2) : "",
  );
  const [maxRingText, setMaxRingText] = useState(
    existing?.max_ring_cents != null ? (existing.max_ring_cents / 100).toFixed(2) : "",
  );
  const [posIcon, setPosIcon] = useState(existing?.pos_icon ?? "");
  const [extraError, setExtraError] = useState<string | null>(null);
  const [taxable, setTaxable] = useState(existing?.is_taxable ?? true);
  // A new department follows its type's usual tax setting until the
  // person ticks the box themselves; a saved one keeps what it has.
  const [taxTouched, setTaxTouched] = useState(existing != null);
  // The department's own rate, typed as a percent. Empty by default
  // (owner, 2026-11-20): only a department with its own rate fills it.
  const [rateText, setRateText] = useState(
    existing?.tax_rate != null ? ratePercentText(existing.tax_rate) : "",
  );
  const [rateError, setRateError] = useState<string | null>(null);
  const [minAge, setMinAge] = useState(existing?.min_age ? String(existing.min_age) : "");
  const [nacs, setNacs] = useState(existing?.nacs_code ?? "");
  const [sortOrder, setSortOrder] = useState(String(existing?.sort_order ?? 0));
  const [parentId, setParentId] = useState(
    existing?.parent_id != null ? String(existing.parent_id) : "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [posError, setPosError] = useState<string | null>(null);
  const [nacsError, setNacsError] = useState<string | null>(null);

  // Where its sales go on the Daily book (DepartmentBookLine). Sent
  // only for a new department or when somebody changed it; a store
  // without the register feed, or a person without the Chart of
  // accounts box, is not asked.
  const feedOn = useSessionStatus().data?.features?.includes(REGISTER_DAY_FLAG) ?? false;
  const accounts = useStoreBookAccounts(feedOn && canDo(LINE_PERM)).data;
  const [linePicked, setLinePicked] = useState<BookLineChoice | null>(null);
  const [lineError, setLineError] = useState<string | null>(null);
  const follows = accounts && type !== ""
    ? typePlace(accounts, type, rules?.book_line ?? null, allowNegative && negative)
    : null;
  // Nobody picked: as it is saved, else what its type says; a type
  // with no line yet asks.
  const keepsLine = existing != null && (
    !existing.book_line_from_type || existing.department_type === type);
  const lineChoice: BookLineChoice = linePicked ?? {
    line: keepsLine && !existing.book_line_from_type
      ? existing.book_line
      : keepsLine || follows != null ? LINE_TYPE : "",
    name: "",
  };

  // Valid parents: top-level departments other than this one
  // (sub-departments go one level deep — the server enforces it,
  // the picker just doesn't offer invalid choices).
  const parentChoices = departments.filter(
    (d) => d.parent_id == null && d.id !== existing?.id,
  );
  const ageChoices = minAge && !AGE_CHOICES.includes(minAge)
    ? [...AGE_CHOICES, minAge] : AGE_CHOICES;

  function onTypeChange(next: DepartmentType) {
    setType(next);
    setTypeError(null);
    const nextRules = typeList?.find((x) => x.key === next);
    if (!taxTouched) setTaxable((nextRules?.allow_tax ?? true) && next === "merchandise");
    // A new department starts with the type's inventory setting.
    if (!existing && nextRules) setTrackInventory(nextRules.default_track_inventory);
  }

  function checkPos(text: string): string | null {
    const codes = parsePosCodes(text);
    const bad = codes.find((c) => !POS_CODE.test(c));
    if (bad) return t("dept.posInvalid", { code: bad });
    for (const code of codes) {
      const owner = departments.find(
        (d) => d.id !== existing?.id && d.pos_codes.includes(code),
      );
      if (owner) return t("dept.posTaken", { code, name: owner.name });
    }
    return null;
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const pErr = checkPos(posText);
    const nErr = NACS_CODE.test(nacs.trim()) ? null : t("dept.nacsInvalid");
    const isTaxable = allowTax && taxable;
    const rate = isTaxable ? parseRatePercent(rateText) : null;
    const rErr = rate != null && Number.isNaN(rate) ? t("dept.taxRateInvalid") : null;
    const margin = allowMargin ? parseRatePercent(marginText) : null;
    const minRing = parseMoneyCents(minRingText);
    const maxRing = parseMoneyCents(maxRingText);
    const xErr = (margin != null && Number.isNaN(margin))
      || Number.isNaN(minRing ?? 0) || Number.isNaN(maxRing ?? 0)
      ? t("dept.settingsInvalid")
      : minRing != null && maxRing != null && minRing > maxRing
        ? t("dept.ringOrder") : null;
    setPosError(pErr);
    setNacsError(nErr);
    setRateError(rErr);
    setExtraError(xErr);
    const tErr = type === "" ? t("dept.typeNeeded") : null;
    setTypeError(tErr);
    const lErr = accounts == null || type === "" ? null
      : lineChoice.line === "" ? t("dept.line.needed")
        : lineChoice.line === LINE_NEW && !lineChoice.name.trim()
          ? t("dept.line.needName") : null;
    setLineError(lErr);
    if (pErr || nErr || rErr || xErr || lErr || type === "") return;
    setBusy(true);
    setError(null);
    const common = {
      name: name.trim(),
      sort_order: Number.parseInt(sortOrder, 10) || 0,
      department_type: type,
      is_taxable: isTaxable,
      nacs_code: nacs.trim(),
      pos_codes: parsePosCodes(posText),
      track_inventory: trackInventory,
      is_negative_sales: allowNegative && negative,
      is_ebt: ebt,
      import_to_deli: deli,
      age_time_restricted: ageTimed,
      pos_icon: posIcon.trim(),
      ...(accounts != null && linePicked != null && {
        book_line: linePicked.line,
        book_line_name: linePicked.line === LINE_NEW
          ? linePicked.name.trim() : null,
      }),
    };
    try {
      if (existing) {
        await updateDepartment(existing.id, {
          ...common,
          // 0 clears the parent link / the age limit / the tax rate
          // (PATCH semantics).
          parent_id: parentId === "" ? 0 : Number(parentId),
          min_age: minAge === "" ? 0 : Number(minAge),
          tax_rate: rate ?? 0,
          // 0 clears the margin and the ring limits (PATCH semantics).
          retail_margin: margin ?? 0,
          min_ring_cents: minRing ?? 0,
          max_ring_cents: maxRing ?? 0,
        });
      } else {
        await createDepartment({
          ...common,
          parent_id: parentId === "" ? null : Number(parentId),
          min_age: minAge === "" ? null : Number(minAge),
          tax_rate: rate,
          retail_margin: margin,
          min_ring_cents: minRing,
          max_ring_cents: maxRing,
        });
      }
      onDone();
    } catch (err) {
      const message = apiErrorMessage(err, t("dept.saveFailed"));
      // A register number held by another department belongs under
      // that field, not in a banner.
      if (err instanceof ApiError && err.status === 409 && /^POS dept no/.test(err.message)) {
        setPosError(message);
      } else {
        setError(message);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className={styles.modalForm} noValidate>
      {error && <Alert tone="error">{error}</Alert>}
      <div className={styles.formGrid}>
        <div className={styles.full}>
          <Field label={t("common.name")}>
            <Input
              type="text" value={name} required maxLength={80} autoFocus
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
        </div>
        <Field
          label={
            <>
              {t("dept.posNo")}
              <InfoTip text={t("dept.posTip")} />
            </>
          }
          hint={t("dept.posHint")}
          error={posError}
        >
          <Input
            type="text" inputMode="numeric" value={posText} maxLength={200}
            className={styles.code}
            onChange={(e) => { setPosText(e.target.value); setPosError(null); }}
            onBlur={() => setPosError(checkPos(posText))}
          />
        </Field>
        <Field
          label={t("dept.typeLabel")}
          hint={type === "" ? undefined : typeHint(type)} error={typeError}
        >
          <Select
            value={type}
            onChange={(e) => onTypeChange(e.target.value as DepartmentType)}
          >
            {type === "" && (
              <option value="" disabled>{t("dept.typeChoose")}</option>
            )}
            <DepartmentTypeOptions />
          </Select>
        </Field>

        {accounts != null && type !== "" && (
          <div className={styles.bookLine}>
            <DepartmentBookLine
              data={accounts}
              value={lineChoice}
              onChange={(next) => { setLinePicked(next); setLineError(null); }}
              follows={follows}
              departmentName={name}
              error={lineError}
            />
          </div>
        )}

        <p className={styles.groupTitle}>{t("dept.salesRules")}</p>
        {/* Taxable and its rate share one row, so ticking the box shows
            the rate beside it without moving the fields below. */}
        {allowTax ? (
        <div className={styles.taxCheck}>
          <Checkbox
            checked={taxable}
            onChange={(next) => {
              setTaxable(next);
              setTaxTouched(true);
              if (!next) setRateError(null);
            }}
          >
            {t("dept.taxableLabel")}
          </Checkbox>
        </div>
        ) : (
          <p className={styles.taxCheck}>{t("dept.noTaxForType")}</p>
        )}
        {allowTax && taxable ? (
          <Field
            label={t("dept.taxRate")}
            hint={rateError ? undefined : t("dept.taxRateHint")}
            error={rateError}
          >
            <Input
              type="text" inputMode="decimal" value={rateText} maxLength={8}
              className={styles.code}
              onChange={(e) => { setRateText(e.target.value); setRateError(null); }}
              onBlur={() => {
                const r = parseRatePercent(rateText);
                setRateError(r != null && Number.isNaN(r) ? t("dept.taxRateInvalid") : null);
              }}
            />
          </Field>
        ) : (
          <span aria-hidden="true" />
        )}
        <Field label={t("dept.minAge")}>
          <Select value={minAge} onChange={(e) => setMinAge(e.target.value)}>
            {ageChoices.map((a) => (
              <option key={a || "none"} value={a}>
                {a ? t("dept.agePlus", { age: a }) : t("dept.noRestriction")}
              </option>
            ))}
          </Select>
        </Field>
        {minAge !== "" && (
          <div className={styles.taxCheck}>
            <Checkbox checked={ageTimed} onChange={setAgeTimed}>
              {t("dept.ageTimed")}
            </Checkbox>
          </div>
        )}
        <Field
          label={
            <>
              {t("dept.nacs")}
              <InfoTip text={t("dept.nacsTip")} />
            </>
          }
          error={nacsError}
        >
          <Input
            type="text" inputMode="numeric" value={nacs} maxLength={10}
            className={styles.code}
            onChange={(e) => { setNacs(e.target.value); setNacsError(null); }}
          />
        </Field>

        {/* Seldom changed, so folded away (a first-time user sees the
            fields a department needs, not twenty boxes). The error
            about them stays outside, where it can be seen. */}
        {extraError && (
          <div className={styles.full}><Alert tone="error">{extraError}</Alert></div>
        )}
        <div className={styles.full}>
          <Disclosure summary={t("dept.moreSettings")}>
            <div className={styles.formGrid}>
              <div className={styles.checkList}>
                <Checkbox checked={trackInventory} onChange={setTrackInventory}>
                  {t("dept.trackInventory")}
                </Checkbox>
                {allowNegative && (
                  <Checkbox checked={negative} onChange={setNegative}>
                    {t("dept.negativeSales")}
                  </Checkbox>
                )}
                <Checkbox checked={ebt} onChange={setEbt}>{t("dept.ebt")}</Checkbox>
                <Checkbox checked={deli} onChange={setDeli}>{t("dept.importToDeli")}</Checkbox>
              </div>
              {allowMargin && (
                <Field label={t("dept.retailMargin")} hint={t("dept.retailMarginHint")}>
                  <Input
                    type="text" inputMode="decimal" value={marginText} maxLength={8}
                    className={styles.code}
                    onChange={(e) => { setMarginText(e.target.value); setExtraError(null); }}
                  />
                </Field>
              )}
              <Field label={t("dept.minRing")}>
                <Input
                  type="text" inputMode="decimal" value={minRingText} maxLength={12}
                  className={styles.code}
                  onChange={(e) => { setMinRingText(e.target.value); setExtraError(null); }}
                />
              </Field>
              <Field label={t("dept.maxRing")}>
                <Input
                  type="text" inputMode="decimal" value={maxRingText} maxLength={12}
                  className={styles.code}
                  onChange={(e) => { setMaxRingText(e.target.value); setExtraError(null); }}
                />
              </Field>
              <Field label={t("dept.posIcon")}>
                <Input
                  type="text" value={posIcon} maxLength={40}
                  onChange={(e) => setPosIcon(e.target.value)}
                />
              </Field>

              <p className={styles.groupTitle}>{t("dept.organize")}</p>
              <Field
                label={
                  <>
                    {t("dept.parent")}
                    <InfoTip text={t("dept.parentTip")} />
                  </>
                }
              >
                <Select
                  value={parentId}
                  onChange={(e) => setParentId(e.target.value)}
                >
                  <option value="">{t("dept.none")}</option>
                  {parentChoices.map((d) => (
                    <option key={d.id} value={d.id}>{d.name}</option>
                  ))}
                </Select>
              </Field>
              <Field
                label={
                  <>
                    {t("dept.sortOrder")}
                    <InfoTip text={t("dept.sortTip")} />
                  </>
                }
              >
                <Input
                  type="number" min={0} value={sortOrder}
                  onChange={(e) => setSortOrder(e.target.value)}
                />
              </Field>
            </div>
          </Disclosure>
        </div>
      </div>
      <ModalActions>
        <Button tone="secondary" type="button" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" busy={busy} disabled={busy || !name.trim()}>
          {existing ? t("common.saveChanges") : t("dept.addButton")}
        </Button>
      </ModalActions>
    </form>
  );
}
