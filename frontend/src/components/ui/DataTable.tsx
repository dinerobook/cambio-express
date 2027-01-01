import {
  Fragment, useCallback, useEffect, useMemo, useRef, useState,
  type CSSProperties, type KeyboardEvent, type MouseEvent, type ReactNode,
} from "react";

import { canDo } from "../../lib/access";
import {
  buildCsv, csvFilename, CsvTooLargeError, CSV_MAX_ROWS, fetchAllPages,
  saveCsv, type CsvPage, type CsvValue,
} from "../../lib/csv";
import { cardLabel, exportTable } from "./dataTableCsv";
import { apiErrorMessage } from "../../lib/api";
import { fmtNumber } from "../../lib/formatters";
import { sortRows } from "../../lib/pagination";
import { rowOpened, takeOpenedRow } from "../../lib/places";
import { useLocalFilters } from "../../lib/useLocalFilters";
import { useT } from "../../i18n";
import { Button } from "./Button";
import { Caret } from "./Caret";
import { FilterBar, type FilterBarProps, type FilterControls } from "./FilterBar";
import { isNarrowed } from "./filterWords";
import { Pager } from "./Pager";
import { Table } from "./Table";
import { TableStates } from "./TableStates";
import { useToast } from "./Toast";
import { tdStyle, thStyle } from "./tokens";
import { moves, useLeavingRow } from "./useLeavingRow";
import { searchRows, SHORT_LIST } from "./wholeList";
import styles from "./DataTable.module.css";

/** One column of a ``<DataTable>``. ``render`` draws the cell;
 *  ``align: "right"`` is for money and counts, and keeps the cell on
 *  one line ("$18,003.00" never breaks after the comma). ``sortKey`` makes the
 *  header a sort button when the table is given ``sort``. */
export interface DataColumn<T> {
  key: string;
  header: ReactNode;
  render: (row: T) => ReactNode;
  align?: "left" | "right";
  /** A day or a moment: one muted, one-line look in every list, so
   *  ``render`` is only ``formatDate(...)``, never a styled span. */
  kind?: "date";
  sortKey?: string;
  /** For a list the browser holds whole: what the table sorts this
   *  column by, all on its own (a name, a count, an ISO day). */
  sortBy?: (row: T) => string | number;
  /** What the cell says, for the table's own search, when a component
   *  writes it and neither ``render`` nor ``csv`` holds the words. */
  words?: (row: T) => string;
  /** Direction a first click sorts this column in (dates and money
   *  read best newest / largest first). Defaults to "asc". */
  sortFirst?: "asc" | "desc";
  /** Label shown beside the value in the phone card view when
   *  ``header`` is not plain text. Empty hides the label. */
  label?: string;
  /** The cell's value in the CSV export, as data: a number or
   *  ``csvMoney(...)`` for money, ``csvTimestamp`` / ``csvDate`` for
   *  dates, plain words for the rest. A column without it (actions,
   *  checkboxes) is left out of the file. */
  csv?: (row: T) => CsvValue;
  /** CSV column name when ``header`` is not plain text (falls back
   *  to ``label``). */
  csvHeader?: string;
}

/** A column that exists only in the CSV file. */
export interface CsvColumn<T> {
  header: string;
  csv: (row: T) => CsvValue;
}

/** Opt-in "Export CSV" for a list (UI-STANDARDS §7 "Export"). The
 *  file holds every row the list's current search, filters and sort
 *  match — not only the page on screen — with the columns that have
 *  a ``csv`` value, headed in the person's language. */
export interface DataTableExport<T> {
  /** File name stem: "transfers" saves ``transfers-2026-11-05.csv``
   *  (the store's day). */
  filename: string;
  /** One page of the SAME list the table shows, with the page's
   *  current filters and sort (the endpoint's envelope). The export
   *  walks every page with it. */
  fetchPage?: (page: number, perPage: number) => Promise<CsvPage<T>>;
  /** For a list the browser already holds whole (sorted and
   *  filtered, before ``pageOf``): exported as given. */
  allRows?: T[];
  /** Data the file should carry that the table has no column for
   *  (a transfer's fee and tax behind its total), after the table's
   *  own columns. */
  extraColumns?: CsvColumn<T>[];
  /** "resource.action" a person needs to see the button. Exporting
   *  takes data out of the app, so it is the Data export page's
   *  right, ``reports.read``, unless a list says otherwise. */
  perm?: string;
}

/** A row that opens (``<DataTable expandable>``). */
export interface DataTableExpand<T> {
  /** What shows under the open row. */
  render: (row: T) => ReactNode;
  /** Accessible name of the row's caret ("Show the entries of
   *  12/11/26", "Show the conversation: Printer jam"). */
  label: (row: T) => string;
}

export interface DataTableSort {
  key: string;
  direction: "asc" | "desc";
  /** Called with the column and the direction it should now sort
   *  in: the active column flips, another starts at its
   *  ``sortFirst``. ``useUrlFilterState({ defaultSort })`` returns
   *  this whole shape. */
  onSort: (key: string, direction: "asc" | "desc") => void;
}

/** The page slice a paged list hands its pager — the
 *  ``api.Core.Pagination`` envelope's fields. */
export interface DataTablePage {
  page: number;
  totalPages: number;
  total: number;
  onPage: (next: number) => void;
  /** Left-aligned extra beside the row count (page totals). */
  leading?: ReactNode;
  /** With ``onPerPage``: the 25 / 50 / 100 rows-per-page picker. */
  perPage?: number;
  onPerPage?: (next: number) => void;
}

/**
 * The shared list table: header cells, row cells, loading skeleton,
 * error with retry, empty state and the pager, in one place so every
 * list in the app looks and behaves the same.
 *
 * - Columns are declared once; the header and every row read them.
 * - ``onRowClick`` makes each row open by mouse AND keyboard
 *   (Enter / Space), announced with ``rowLabel``.
 * - ``expandable`` lets a row open to a full-width panel under it (a
 *   ticket's conversation, a day's deposits, a shift's history): a
 *   caret button leads the row, on the left, pointing right when
 *   closed and down when open; a click on the row (when it has no
 *   ``onRowClick`` of its own) or on the caret toggles it; several
 *   rows may be open at once. The ONE open-row pattern
 *   (UI-STANDARDS §5 "Open and close").
 * - ``page`` adds the shared ``<Pager>`` with "Showing a–b of N"
 *   and, given ``perPage`` + ``onPerPage``, the rows-per-page picker.
 * - The header stays pinned while the list scrolls (the table scrolls
 *   inside a box at most ~70% of the screen tall).
 * - Under phone width (36rem) each row becomes a card of
 *   "label  value" lines, so nothing scrolls sideways.
 *
 * Small tables inside forms (daily-book boxes, receipts, the
 * permission grid) keep the bare ``<Table>``; this is for lists.
 */
interface TableProps<T> {
  /** The search box's placeholder ("Search by name or phone").
   *  A paged list must give it, with `controls`, and asks its server.
   *  A list the browser holds whole needs nothing: the table itself
   *  searches what its rows show, and the box is there once there are
   *  more rows than one reads at a glance (`SHORT_LIST`). `false`: no
   *  box, for a form drawn as a table or a list inside a list. */
  search?: string | false;
  columns: DataColumn<T>[];
  rows: T[] | undefined;
  /** Stable key per row; the index is there for feeds with no id. */
  rowKey: (row: T, index: number) => string | number;
  onRowClick?: (row: T) => void;
  /** With ``onRowClick``: which rows open. A row this says no to is a
   *  plain row (no button role, no hover), for a list where only some
   *  records have a popup of their own (the Daily book's lines: only
   *  the store's own open its form). Default: every row. */
  rowOpens?: (row: T) => boolean;
  /** Accessible name for a clickable row ("Open transfer 123"). */
  rowLabel?: (row: T) => string;
  rowClassName?: (row: T) => string | undefined;
  isLoading?: boolean;
  isError?: boolean;
  error?: unknown;
  onRetry?: () => void;
  errorMessage?: string;
  /** What a list with nothing in it says, and its next step: its Add
   *  button. While its own search or a filter is on, the table says
   *  "Nothing matches" by itself instead: never ask that here. */
  emptyTitle: string;
  emptyBody?: ReactNode;
  emptyCta?: ReactNode;
  /** Only where "Nothing matches" says too little ("Nothing is
   *  running low"). */
  noMatchTitle?: string;
  noMatchBody?: ReactNode;
  page?: DataTablePage;
  sort?: DataTableSort;
  /** Rows that open to a full-width panel under them. */
  expandable?: DataTableExpand<T>;
  /** Optional ``<tfoot>`` content (totals rows). */
  footer?: ReactNode;
  /** Adds the "Export CSV" button at the top of the table, on the
   *  right of the search and filters (`controls`, `search`, `filters`,
   *  `tools`, `actions`: the kit <FilterBar>, drawn as the table's own
   *  top; UI-STANDARDS §7). They stay put while the list loads or comes
   *  back empty, so a search that matched nothing can be changed. */
  exportCsv?: DataTableExport<T>;
}

export type DataTableProps<T, K extends string = string> =
  TableProps<T> & Omit<FilterBarProps<K>, "className" | "search">;

export function DataTable<T, K extends string = string>({
  columns, rows, rowKey, onRowClick, rowOpens, rowLabel, rowClassName,
  isLoading = false, isError = false, error, onRetry,
  errorMessage, emptyTitle, emptyBody, emptyCta, noMatchTitle, noMatchBody, page, sort, expandable, footer,
  exportCsv, controls, search, searchLabel, filters, tools, actions,
}: DataTableProps<T, K>) {
  const t = useT();
  // A list held whole (not paged, no totals row under it) is searched
  // and sorted right here, whatever page it is on.
  const whole = page == null && footer == null;
  const ownBox = useLocalFilters({ q: "" });
  const box = (controls ?? ownBox) as FilterControls;
  const searchesHere = whole && search == null && "q" in box.params;
  const typed = searchesHere ? box.params.q : "";
  const [ownSort, setOwnSort] = useState<OwnSort | null>(null);
  const sortsHere = whole && columns.some((c) => c.sortBy);
  const order: DataTableSort | undefined = sort ?? (sortsHere ? {
    key: ownSort?.key ?? "", direction: ownSort?.direction ?? "asc",
    onSort: (key, direction) => setOwnSort({ key, direction }),
  } : undefined);
  const list = useMemo(() => {
    const found = searchRows(rows ?? NO_ROWS as T[], columns, typed);
    const by = sortsHere && columns.find((c) => c.sortBy && c.key === order?.key)?.sortBy;
    return by ? sortRows(found, { by }, "by", order?.direction) : found;
  }, [rows, columns, typed, sortsHere, order?.key, order?.direction]);
  const searchBox = searchesHere
    ? (typed || (rows?.length ?? 0) > SHORT_LIST ? t("table.search") : undefined)
    : controls ? search || undefined : undefined;
  const { shown, gap, leavingRow } = useLeavingRow(
    list, rowKey, `${typed}|${order?.key}|${order?.direction}`,
  );
  const [openKeys, setOpenKeys] = useState<ReadonlySet<string | number>>(() => new Set());
  // The panel just closed: drawn until it has folded away.
  const [folds, setFolds] = useState<string | number | null>(null);
  const toggleKey = (k: string | number) => {
    setFolds(openKeys.has(k) && moves() ? k : null);
    setOpenKeys((cur) => {
      const next = new Set(cur);
      if (next.has(k)) next.delete(k); else next.add(k);
      return next;
    });
  };
  // Back from a record: its row is brought into view and marked for a
  // moment (lib/places.ts), once, when the rows are first here.
  const [marked, setMarked] = useState<string | null>(null);
  const looked = useRef(false);
  const table = columns.map((c) => c.key).join();
  const rowId = (row: T, index: number) => `${table}:${rowKey(row, index)}`;
  useEffect(() => {
    if (looked.current || !onRowClick || !rows?.length) return;
    looked.current = true;
    setMarked(takeOpenedRow((id) => rows.some((r, i) => rowId(r, i) === id)));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the rows first arrive
  }, [rows]);
  const markedRow = useCallback((tr: HTMLTableRowElement | null) => {
    tr?.scrollIntoView?.({ block: "center" });
  }, []);
  // Its last row was deleted, paid or verified, or an old link names a
  // page there is not any more: back to the last page there is, never
  // "nothing here" over a list that has rows. Asked once: until that page
  // is there, the old empty answer is still the one shown.
  const pastEnd = !isLoading && !isError && rows != null && rows.length === 0
    && page != null && page.total > 0 && page.page > page.totalPages;
  const lastPage = page?.totalPages ?? 1;
  const onPage = useRef(page?.onPage);
  useEffect(() => { onPage.current = page?.onPage; });
  useEffect(() => {
    if (pastEnd) onPage.current?.(lastPage);
  }, [pastEnd, lastPage]);
  const waits = isLoading || pastEnd;
  const showStates = waits || isError || list.length === 0;
  const canExport = Boolean(exportCsv && canDo(exportCsv.perm ?? EXPORT_PERM)) && !showStates;
  // The bar is always the first child, so the search box inside it is
  // never remounted (no lost focus) when the list swaps for a state.
  const hasSearch = searchBox != null || (controls != null && (filters?.length ?? 0) > 0);
  const bar = (hasSearch || tools || actions || canExport) ? (
    <FilterBar
      className={styles.toolbar}
      controls={box as FilterControls<K>} search={searchBox} searchLabel={searchLabel}
      filters={filters} tools={tools}
      actions={(actions || canExport) && (
        <>
          {actions}
          {canExport && exportCsv && (
            <ExportButton
              // The file is what is on screen: searched and sorted.
              spec={whole && exportCsv.allRows ? { ...exportCsv, allRows: list } : exportCsv}
              columns={columns} rowKey={rowKey}
            />
          )}
        </>
      )}
    />
  ) : null;
  if (showStates) {
    const empty = isNarrowed({ controls: box as FilterControls<K>, search: searchBox, filters })
      ? {
        emptyTitle: noMatchTitle ?? t("table.noMatch"),
        emptyBody: noMatchBody ?? (noMatchTitle ? undefined : t("table.noMatchBody")),
      }
      : { emptyTitle, emptyBody, emptyCta };
    return (
      <>
        {bar}
        <TableStates
          isLoading={waits}
          isError={isError}
          error={error}
          isEmpty={!waits && !isError && list.length === 0}
          onRetry={onRetry ?? (() => {})}
          errorMessage={errorMessage}
          {...empty}
          cols={Math.min(columns.length, 6)}
        />
      </>
    );
  }

  return (
    <>
    {bar}
    <div className={expandable ? `${styles.root} ${styles.expandable}` : styles.root}>
      <Table>
        <thead>
          <tr>
            {expandable && (
              <th scope="col" className={styles.toggleCell} style={thStyle}>
                <span className={styles.srOnly}>{t("table.openRow")}</span>
              </th>
            )}
            {columns.map((c) => (
              <HeaderCell key={c.key} column={c} sort={order} />
            ))}
          </tr>
        </thead>
        <tbody style={gap ? { "--gap": `${gap}px` } as CSSProperties : undefined}>
          {shown.map(({ row, key, index, leaves, closes }) => {
            const extra = rowClassName?.(row);
            const isOpen = expandable != null && !leaves && openKeys.has(key);
            // A row with its own job (open a record) keeps it; a row
            // that only opens toggles from anywhere on it.
            const clickable = Boolean(onRowClick) && (rowOpens?.(row) ?? true);
            const togglesOnClick = expandable != null && !clickable;
            const back = marked === rowId(row, index);
            const open = () => {
              rowOpened(rowId(row, index));
              onRowClick?.(row);
            };
            const onClick = (e: MouseEvent<HTMLTableRowElement>) => {
              // A button, link or field inside the row does its own
              // job; only a click on the row itself opens it.
              if (insideControl(e.target, e.currentTarget)) return;
              open();
            };
            const onKeyDown = (e: KeyboardEvent<HTMLTableRowElement>) => {
              if (e.target !== e.currentTarget) return;
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                open();
              }
            };
            const folding = expandable != null && !leaves && !isOpen && folds === key;
            const panel = isOpen || folding ? expandable.render(row) : null;
            const rowClasses = [
              clickable || togglesOnClick ? styles.clickable : "",
              isOpen ? styles.openRow : "",
              back ? styles.leftHere : "",
              leaves ? styles.leaves : closes ? styles.closes : "",
              extra ?? "",
            ].join(" ").trim() || undefined;
            return (
              <Fragment key={key}>
              <tr
                ref={leaves ? leavingRow : back ? markedRow : undefined}
                inert={leaves || undefined}
                aria-hidden={leaves || undefined}
                className={rowClasses}
                {...(clickable ? {
                  role: "button",
                  tabIndex: 0,
                  "aria-label": rowLabel?.(row),
                  onClick,
                  onKeyDown,
                } : {})}
                {...(togglesOnClick ? {
                  // The caret button is the keyboard's way in; a
                  // mouse or finger may use the whole row.
                  onClick: (e: MouseEvent<HTMLTableRowElement>) => {
                    if (insideControl(e.target, e.currentTarget)) return;
                    toggleKey(key);
                  },
                } : {})}
              >
                {expandable && (
                  <td className={styles.toggleCell} style={tdStyle} data-label="">
                    <button
                      type="button"
                      className={styles.toggle}
                      aria-expanded={isOpen}
                      aria-label={expandable.label(row)}
                      onClick={() => toggleKey(key)}
                    >
                      <Caret open={isOpen} />
                    </button>
                  </td>
                )}
                {columns.map((c) => (
                  <td
                    key={c.key}
                    data-label={cardLabel(c)}
                    className={c.align === "right" ? styles.right : c.kind === "date" ? styles.date : undefined}
                    style={c.align === "right" ? { ...tdStyle, textAlign: "right" } : tdStyle}
                  >
                    {c.render(row)}
                  </td>
                ))}
              </tr>
              {(isOpen || folding) && (
                <tr
                  className={closes ? `${styles.panelRow} ${styles.closes}` : styles.panelRow}
                  inert={folding || undefined}
                  aria-hidden={folding || undefined}
                >
                  <td colSpan={columns.length + 1} className={styles.panel}>
                    <div
                      className={folding ? `${styles.panelBody} ${styles.folds}` : styles.panelBody}
                      onAnimationEnd={folding ? (e) => {
                        if (e.target === e.currentTarget) setFolds(null);
                      } : undefined}
                    >
                      {panel}
                    </div>
                  </td>
                </tr>
              )}
              </Fragment>
            );
          })}
        </tbody>
        {footer && <tfoot>{footer}</tfoot>}
      </Table>
      {/* A list long enough to search says how many it holds. */}
      {!page && searchesHere && searchBox && (
        <Pager
          page={1} totalPages={1} onPage={() => {}}
          total={list.length} pageRows={list.length}
        />
      )}
      {page && (
        <Pager
          page={page.page}
          totalPages={page.totalPages}
          onPage={page.onPage}
          total={page.total}
          pageRows={list.length}
          leading={page.leading}
          perPage={page.perPage}
          onPerPage={page.onPerPage}
        />
      )}
    </div>
    </>
  );
}

interface OwnSort { key: string; direction: "asc" | "desc" }
const NO_ROWS: unknown[] = [];
const EXPORT_PERM = "reports.read";

function ExportButton<T>({
  spec, columns, rowKey,
}: {
  spec: DataTableExport<T>;
  columns: DataColumn<T>[];
  rowKey: (row: T, index: number) => string | number;
}) {
  const t = useT();
  const toast = useToast();
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    try {
      const all = spec.fetchPage
        ? await fetchAllPages(spec.fetchPage)
        : spec.allRows ?? [];
      const { headers, data } = exportTable(
        columns, all, rowKey, spec.extraColumns,
      );
      saveCsv(buildCsv(headers, data), csvFilename(spec.filename));
    } catch (err) {
      toast({
        tone: "error",
        message: err instanceof CsvTooLargeError
          ? t("table.exportTooLarge", {
            count: fmtNumber(err.total), max: fmtNumber(CSV_MAX_ROWS),
          })
          : apiErrorMessage(err, t("table.exportFailed")),
      });
    } finally {
      setBusy(false);
    }
  }

  // Default size: the same height as the search and filters beside it.
  return (
    <Button tone="secondary" busy={busy} onClick={() => { void run(); }}>
      {busy ? t("table.exporting") : t("table.exportCsv")}
    </Button>
  );
}

const CONTROLS = "a, button, input, select, textarea, label, [role='menu'], [role='dialog']";

function insideControl(target: EventTarget, row: HTMLElement): boolean {
  if (!(target instanceof Element)) return false;
  // React bubbles events out of portals (RowActions' phone sheet,
  // dialogs): a click that is not in the row's own DOM is not a
  // click on the row.
  if (!row.contains(target)) return true;
  const hit = target.closest(CONTROLS);
  return hit != null && hit !== row && row.contains(hit);
}


function HeaderCell<T>({
  column, sort,
}: { column: DataColumn<T>; sort?: DataTableSort }) {
  const align = column.align === "right" ? "right" : "left";
  const sortKey = column.sortKey ?? (column.sortBy && column.key);
  if (!sort || !sortKey) {
    return (
      <th scope="col" style={{ ...thStyle, textAlign: align }}>
        {column.header}
      </th>
    );
  }
  const active = sort.key === sortKey;
  const ariaSort = active
    ? sort.direction === "asc" ? "ascending" : "descending"
    : "none";
  return (
    <th scope="col" aria-sort={ariaSort} style={{ ...thStyle, textAlign: align, padding: 0 }}>
      <button
        type="button"
        className={styles.sortBtn}
        style={{ justifyContent: align === "right" ? "flex-end" : "flex-start" }}
        onClick={() => sort.onSort(
          sortKey,
          active
            ? sort.direction === "asc" ? "desc" : "asc"
            : column.sortFirst ?? "asc",
        )}
      >
        {column.header}
        <span aria-hidden="true" className={active ? styles.arrowActive : styles.arrow}>
          {active ? (sort.direction === "asc" ? "▲" : "▼") : "↕"}
        </span>
      </button>
    </th>
  );
}
