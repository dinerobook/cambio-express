import { useMemo, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  createDepartment, deleteDepartment, updateDepartment, useDepartments,
  useDepartmentTypes, useMissingDepartmentNumbers, type Department,
  type MissingDepartmentNumber,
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
  Alert, Button, ButtonLink, Checkbox, ConfirmDialog, DataTable, EmptyState,
  ErrorState, Field, InfoTip, Input, Loading, Modal, ModalActions, Pill, RowActions,
  Section, SectionTitle, Select, useToast,
  type DataColumn,
} from "./ui";
import styles from "./DepartmentsManager.module.css";
import { DepartmentImportModal } from "./DepartmentImportModal";
import DepartmentAnswerFields, { DepartmentTypeField } from "./DepartmentAnswerFields";
import { DepartmentsToAnswer } from "./DepartmentsToAnswer";
import { DepartmentTaxFields } from "./DepartmentTaxFields";
import { REGISTER_DAY_FLAG } from "./navConfig";
import { MERCHANDISE, NONE, lineNaming } from "../lib/storeBookLines";
import { groupName, groupNameOf, ratePercentText, taxText } from "../lib/departmentTypes";
import { showFirstError } from "../lib/showFirstError";
import { useDepartmentAnswer } from "../lib/useDepartmentAnswer";
import { useDepartmentTax } from "../lib/useDepartmentTax";
import { t, tn, useT } from "../i18n";

// The store's department setup (Setup → Departments, the one place
// departments are set up; owner, 2026-11-19). The form has the fields
// of Gilbarco's Department Maintenance and no other (owner,
// 2026-12-23), so a person copies one screen to the other, plus the
// department's type (Merchandise, Lottery, Service, Fuel, Misc;
// `useDepartmentAnswer`) with the box that type opens. Whether it shows on the Daily book, In
// or Out, is said on the Chart of accounts, not here. The register
// number is the register-import mapping itself, so setting it here is
// what tells the import which department a sale belongs to.

// Add (and import), Edit and Delete are three boxes (owner,
// 2026-12-10). A store's Admin has Add and Edit; Delete only once the
// platform gives it, from the store page's Admin role.
const ADD_PERM = "departments.create";
const EDIT_PERM = "departments.update";
const DELETE_PERM = "departments.delete";
// Where its sales go is the Chart of accounts'.
const LINE_PERM = "chart_of_accounts.update";
// Passport's own starting product code: general merchandise.
const NACS_START = "400";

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
  const groups = useDepartmentTypes().data?.groups;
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
  const [typeFilter, setTypeFilter] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; direction: "asc" | "desc" }>(
    { key: "name", direction: "asc" },
  );
  const canEdit = canDo(EDIT_PERM);
  const canAdd = canDo(ADD_PERM);
  const missing = useMissingDepartmentNumbers(canAdd).data?.numbers ?? [];
  const all = departments.data?.departments;
  // Where the sales go, in a store with the register feed.
  const feedOn = useSessionStatus().data?.features?.includes(REGISTER_DAY_FLAG) ?? false;
  const accounts = useStoreBookAccounts(feedOn && canDo(LINE_PERM)).data;
  const lineNames = useMemo(
    () => (accounts ? lineNaming(accounts) : null), [accounts],
  );

  const rows = useMemo(() => {
    if (!all) return undefined;
    const typeOf = (d: Department) => groupNameOf(d.type_group, groups);
    const q = query.trim().toLowerCase();
    const filtered = all.filter((d) => {
      if (typeFilter && d.type_group !== typeFilter) return false;
      if (!q) return true;
      return (
        d.name.toLowerCase().includes(q)
        || d.pos_codes.some((c) => c.toLowerCase().includes(q))
        || typeOf(d).toLowerCase().includes(q)
      );
    });
    const dir = sort.direction === "asc" ? 1 : -1;
    return [...filtered].sort((a, b) => {
      let cmp = 0;
      if (sort.key === "pos") cmp = posSortValue(a) - posSortValue(b);
      else if (sort.key === "type") cmp = typeOf(a).localeCompare(typeOf(b));
      if (cmp === 0 || Number.isNaN(cmp)) cmp = a.name.localeCompare(b.name);
      return cmp * dir;
    });
  }, [all, query, typeFilter, sort, groups]);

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
          {d.wrong_way && <span><Pill tone="warning">{t("dept.wrongWay.pill")}</Pill></span>}
        </span>
      ),
    },
    {
      key: "type", header: t("dept.colType"), label: t("dept.colType"), sortKey: "type",
      render: (d) => (
        <span className={styles.nameCell}>
          <span>
            {groupNameOf(d.type_group, groups) || <span className="ds-muted">—</span>}
          </span>
          {d.is_negative_sales && (
            <span className={styles.sub}>{t("dept.negativeShort")}</span>
          )}
          {d.commission_rate != null && (
            <span className={styles.sub}>
              {d.commission_since
                ? t("dept.commission.keptSince", {
                    rate: ratePercentText(d.commission_rate), day: formatDate(d.commission_since),
                  })
                : t("dept.commission.kept", { rate: ratePercentText(d.commission_rate) })}
            </span>
          )}
        </span>
      ),
    },
    ...(accounts && lineNames ? [{
      key: "goes", header: t("dept.colGoes"), label: t("dept.colGoes"),
      render: (d: Department) => (
        d.waiting ? <Pill tone="warning">{t("dept.line.waiting")}</Pill>
          : d.book_line === MERCHANDISE ? t("dept.line.merchandise")
            : d.book_line === NONE ? t("dept.line.none")
              : lineNames.get(d.book_line) ?? d.book_line
      ),
    }] : []),
    {
      key: "tax", header: t("dept.colTax"), label: t("dept.colTax"),
      render: (d) => taxText(d),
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
      // The row opens the department like every row; "Change" says so
      // in a word on this list (owner, 2026-12-23; UI-STANDARDS §7).
      render: (d) => (
        <RowActions
          title={d.name}
          actions={[
            {
              label: t("dept.change"), perm: EDIT_PERM, onClick: () => setEditing(d),
            },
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
  const waiting = (all ?? []).filter((d) => d.waiting).length;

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
      {all != null && canEdit && (
        <DepartmentsToAnswer departments={all} onSaved={refresh} />
      )}
      {waiting > 0 && canDo(LINE_PERM) && (
        <div className={styles.missing} role="region" aria-label={t("dept.waiting.aria")}>
          <div className={styles.waiting}>
            <span>
              <strong>{tn("dept.waiting.count", waiting, fmtNumber)}</strong>{" "}
              {t("dept.waiting.body")}
            </span>
            <ButtonLink to="/account/chart-of-accounts">
              {t("dept.waiting.go")}
            </ButtonLink>
          </div>
        </div>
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
              onChange={(e) => setTypeFilter(e.target.value)}
            >
              <option value="">{t("dept.allTypes")}</option>
              {(groups ?? []).map((g) => (
                <option key={g.key} value={g.key}>{groupName(g)}</option>
              ))}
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
      size="lg"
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
  // Its type, the negative tick and the commission.
  const answer = useDepartmentAnswer({ name, existing });
  const tax = useDepartmentTax(answer, existing);
  const [ebt, setEbt] = useState(existing?.is_ebt ?? false);
  const [discountable, setDiscountable] = useState(existing?.is_discountable ?? false);
  const [departmentKey, setDepartmentKey] = useState(existing?.is_department_key ?? false);
  const [couponKey, setCouponKey] = useState(existing?.is_coupon_key ?? false);
  const [tillReport, setTillReport] = useState(existing?.on_till_report ?? false);
  const [minAge, setMinAge] = useState(existing?.min_age ? String(existing.min_age) : "");
  const [nacs, setNacs] = useState(existing?.nacs_code ?? NACS_START);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);
  const [posError, setPosError] = useState<string | null>(null);
  const [nacsError, setNacsError] = useState<string | null>(null);

  const ageChoices = minAge && !AGE_CHOICES.includes(minAge)
    ? [...AGE_CHOICES, minAge] : AGE_CHOICES;

  function checkName(text: string): string | null {
    const typed = text.trim().toLowerCase();
    if (typed === "") return t("dept.nameNeeded");
    const taken = departments.find(
      (d) => d.id !== existing?.id && d.name.toLowerCase() === typed,
    );
    return taken ? t("deptImport.problem.name_taken", { name: taken.name }) : null;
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

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const nameErr = checkName(name);
    const pErr = checkPos(posText);
    const nErr = NACS_CODE.test(nacs.trim()) ? null : t("dept.nacsInvalid");
    setNameError(nameErr);
    setPosError(pErr);
    setNacsError(nErr);
    const taxed = tax.check();
    const said = answer.check();
    if (nameErr || pErr || nErr || taxed == null || said == null) {
      showFirstError(form);
      return;
    }
    setBusy(true);
    setError(null);
    const common = {
      name: name.trim(),
      ...said,
      is_taxable: taxed.is_taxable,
      nacs_code: nacs.trim(),
      pos_codes: parsePosCodes(posText),
      is_ebt: ebt,
      is_discountable: discountable,
      is_department_key: departmentKey,
      is_coupon_key: couponKey,
      on_till_report: tillReport,
    };
    try {
      if (existing) {
        await updateDepartment(existing.id, {
          ...common,
          // 0 clears the age limit and the tax (PATCH semantics).
          min_age: minAge === "" ? 0 : Number(minAge),
          tax_rate: taxed.tax_rate ?? 0,
        });
      } else {
        await createDepartment({
          ...common,
          min_age: minAge === "" ? null : Number(minAge),
          tax_rate: taxed.tax_rate,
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
      showFirstError(form);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="ds-form ds-form--roomy" noValidate>
      {error && (
        <div data-save-error tabIndex={-1}><Alert tone="error">{error}</Alert></div>
      )}
      <div className={styles.formGrid}>
        <div className={styles.full}>
          <Field label={t("common.name")} error={nameError} required>
            <Input
              type="text" value={name} maxLength={80} autoFocus
              onChange={(e) => { setName(e.target.value); setNameError(null); }}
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
        <DepartmentTypeField answer={answer} />
        <div className={styles.full}>
          {existing?.wrong_way && answer.asSaved && (
            <Alert tone="warning">
              {answer.negative ? t("dept.wrongWay.out") : t("dept.wrongWay.in")}
            </Alert>
          )}
          <DepartmentAnswerFields answer={answer} typeApart>
            <DepartmentTaxFields tax={tax} existing={existing} />
          </DepartmentAnswerFields>
        </div>

        {/* The rest of Gilbarco's Department Maintenance screen, in its
            words, all in sight (owner, 2026-12-23). */}
        <div className={styles.group}>
          <SectionTitle tip={t("dept.registerTip")}>{t("dept.register")}</SectionTitle>
        </div>
        <Field label={t("dept.minAge")}>
          <Select value={minAge} onChange={(e) => setMinAge(e.target.value)}>
            {ageChoices.map((a) => (
              <option key={a || "none"} value={a}>
                {a ? t("dept.agePlus", { age: a }) : t("dept.noRestriction")}
              </option>
            ))}
          </Select>
        </Field>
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
        <div className={styles.checkGrid}>
          <Checkbox checked={ebt} onChange={setEbt}>{t("dept.ebt")}</Checkbox>
          <Checkbox checked={discountable} onChange={setDiscountable}>
            {t("dept.discountable")}
          </Checkbox>
          <Checkbox checked={departmentKey} onChange={setDepartmentKey}>
            {t("dept.departmentKey")}
          </Checkbox>
          <Checkbox checked={couponKey} onChange={setCouponKey}>
            {t("dept.couponKey")}
          </Checkbox>
          <Checkbox checked={tillReport} onChange={setTillReport}>
            {t("dept.tillReport")}
          </Checkbox>
        </div>
      </div>
      <ModalActions>
        <Button tone="secondary" type="button" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" busy={busy} disabled={busy || !answer.settled}>
          {existing ? t("common.saveChanges") : t("dept.addButton")}
        </Button>
      </ModalActions>
    </form>
  );
}
