import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  deleteDepartment, useDepartments, useDepartmentTypes,
  useMissingDepartmentNumbers, type Department, type MissingDepartmentNumber,
} from "../api/dayclose";
import { useSessionStatus } from "../api/account";
import { BELL_QUERY_KEY } from "../api/bell";
import { useStoreBookAccounts } from "../api/storebook";
import { canDo } from "../lib/access";
import { useLocalFilters } from "../lib/useLocalFilters";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { formatDate } from "../lib/datetime";
import {
  Button, ButtonLink, Card, ConfirmDelete, DataTable, EmptyState, ErrorState,
  InfoTip, Loading, PageHeader, Pill, RowActions, type DataColumn,
} from "./ui";
import styles from "./DepartmentsManager.module.css";
import { DefaultDepartmentsModal } from "./DefaultDepartmentsModal";
import { DepartmentImportModal } from "./DepartmentImportModal";
import { DepartmentModal } from "./DepartmentModal";
import { NumberFitsModal } from "./NumberFitsModal";
import { PageCrumbs } from "./PageCrumbs";
import { DepartmentsToAnswer } from "./DepartmentsToAnswer";
import { REGISTER_DAY_FLAG } from "./navConfig";
import { MERCHANDISE, NONE, lineNaming } from "../lib/storeBookLines";
import { groupName, groupNameOf, ratePercentText, taxText } from "../lib/departmentTypes";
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

function posSortValue(d: Department): number {
  const first = d.pos_codes.find((c) => /^\d+$/.test(c));
  return first == null ? Number.POSITIVE_INFINITY : Number(first);
}

type SortKey = "pos" | "name" | "type";

/** The page: header, what waits for an answer, list. */
export default function DepartmentsManager() {
  useT(); // re-render on a language switch
  const departments = useDepartments();
  const groups = useDepartmentTypes().data?.groups;
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  // "Set up" on a number the register sold under: the form opens with
  // the number and the register's own name for it.
  const [prefill, setPrefill] = useState<MissingDepartmentNumber | null>(null);
  // The same number, when a department without one looks like it: asked
  // before the form opens.
  const [fitting, setFitting] = useState<MissingDepartmentNumber | null>(null);
  const [editing, setEditing] = useState<Department | null>(null);
  const [importing, setImporting] = useState(false);
  const [defaults, setDefaults] = useState(false);
  const [deleting, setDeleting] = useState<Department | null>(null);
  const filters = useLocalFilters({ q: "", type: "" });
  const { q: query, type: typeFilter } = filters.params;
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

  const importButton = (
    <Button tone="secondary" perm={ADD_PERM} onClick={() => setImporting(true)}>
      {t("deptImport.open")}
    </Button>
  );
  const defaultsButton = (
    <Button tone="secondary" perm={ADD_PERM} onClick={() => setDefaults(true)}>
      {t("deptDefaults.open")}
    </Button>
  );
  const add = (
    <Button perm={ADD_PERM} onClick={() => setAdding(true)}>{t("dept.add")}</Button>
  );

  function setUp(m: MissingDepartmentNumber) {
    setPrefill(m);
    setAdding(true);
  }

  return (
    <>
      <PageCrumbs />
      <PageHeader
        title={t("dept.title")} tip={t("dept.tip")}
        actions={canAdd && <>{importButton}{defaultsButton}{add}</>}
      />
      {missing.length > 0 && (
        <MissingNumbers
          numbers={missing}
          // Putting a number on a department is a change of it.
          onSetUp={(m) => { if (m.fits && canEdit) setFitting(m); else setUp(m); }}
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
      {/* Nothing is in a new store by itself: the ready-made ones come
          with their button (owner, 2026-12-31). */}
      {empty && (
        <Card>
          <EmptyState
            title={t("dept.empty")}
            body={t("dept.emptyBody")}
            cta={canAdd && <>{add}{defaultsButton}{importButton}</>}
          />
        </Card>
      )}
      {all != null && !empty && (
        <Card>
          <DataTable
            controls={filters}
            search={t("dept.searchPlaceholder")}
            filters={[{
              key: "type", label: t("dept.colType"), any: t("pb.all"),
              options: (groups ?? []).map((g) => ({ value: g.key, label: groupName(g) })),
            }]}
            actions={(
              <span className="ds-muted">
                {tn("dept.count", rows?.length ?? 0, fmtNumber)}
              </span>
            )}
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
        </Card>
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
      <DefaultDepartmentsModal
        open={defaults}
        onClose={() => setDefaults(false)}
        onDone={() => { setDefaults(false); refresh(); }}
      />
      <NumberFitsModal
        number={fitting}
        onNo={() => { if (fitting) setUp(fitting); setFitting(null); }}
        onDone={() => { setFitting(null); refresh(); }}
        onClose={() => setFitting(null)}
      />
      <ConfirmDelete
        item={deleting}
        title={(d) => t("dept.deleteTitle", { name: d.name })}
        message={() => t("dept.deleteBody")}
        run={(d) => deleteDepartment(d.id)}
        done={(d) => t("dept.deleted", { name: d.name })}
        failed={t("dept.deleteFailed")}
        onDone={refresh}
        onClose={() => setDeleting(null)}
      />
    </>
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
