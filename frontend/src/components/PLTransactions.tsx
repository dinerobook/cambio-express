import { useCallback, useMemo, useState } from "react";

import { useRefreshBank } from "../api/bankSync";
import {
  acceptPLSuggestions, fetchPLTransactions, MONTHLY_LINES, monthlyLineName,
  setEntryCategory, usePLTransactions, type PLEntryTarget,
  type PLTransactionFilters, type PLTransactionRow, type PLTransactionView,
} from "../api/monthly";
import {
  AppLink, Button, DataTable, Input, Pill, Select, TabsBar, TabsButton, useToast,
  type DataColumn, type PillTone,
} from "./ui";
import { apiErrorMessage } from "../lib/api";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { hasPermission } from "../lib/permissions";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { csvDate, formatDate } from "../lib/datetime";
import { csvMoney } from "../lib/csv";
import { dayListText } from "../lib/dayList";
import { t, tn, useT, type MessageKey } from "../i18n";
import styles from "./PLTransactions.module.css";

// The Monthly P&L's Transactions tab (Monthly INVARIANTS
// "Transactions"): every dollar of the month, one row each — bank
// rows, daily book entries and day figures, the return-check line,
// typed lines. Counted rows add up to the statement. It only shows
// what each line is made of (owner, 2026-12-23): bank rows are
// answered in one place, Reconcile, and each links there; only a
// daily book entry moves to another line here. Filters live in the URL
// (view, line, source, search) like every list, so a statement line
// links straight to its rows (`?tab=transactions&line=…`).

const VIEWS: ReadonlyArray<{ view: PLTransactionView; label: MessageKey }> = [
  { view: "in_pl", label: "plTx.viewInPl" },
  { view: "not_pl", label: "plTx.viewNotPl" },
];

const STATUS: Record<PLTransactionRow["status"], { label: MessageKey; tone: PillTone }> = {
  rule: { label: "plTx.status.rule", tone: "accent" },
  person: { label: "plTx.status.person", tone: "accent" },
  added: { label: "plTx.status.added", tone: "info" },
  matched: { label: "plTx.status.matched", tone: "info" },
  to_review: { label: "plTx.status.to_review", tone: "warning" },
  not_in_pl: { label: "plTx.status.not_in_pl", tone: "neutral" },
  daily: { label: "plTx.status.daily", tone: "info" },
  returned_checks: { label: "plTx.status.returned_checks", tone: "info" },
  typed: { label: "plTx.status.typed", tone: "neutral" },
  bank_wins: { label: "plTx.status.bank_wins", tone: "neutral" },
  typed_wins: { label: "plTx.status.typed_wins", tone: "neutral" },
  ach: { label: "plTx.status.ach", tone: "accent" },
};

/** A bank row where it is answered: Reconcile, on its day. */
function reconcileLink(r: PLTransactionRow): string {
  const day = r.bank_date || r.day || "";
  return `/bank-transactions?${new URLSearchParams({
    tab: "reconciled", posted_from: day, posted_to: day, q: r.description,
  }).toString()}`;
}

/** The line a daily entry of a kind counts on when nobody moved it
 *  (the server's `entry_categories.movable_kinds`). */
const ENTRY_KIND_LINES: Record<string, string> = {
  cash_purchase: "cash_purchases",
  check_purchase: "check_purchases",
  cash_expense: "cash_expenses",
  check_expense: "check_expenses",
};

/** Where a row comes from, in words. */
function plSourceText(r: PLTransactionRow): string {
  switch (r.source) {
    case "bank":
      return r.description || t("plTx.src.bank");
    case "entry":
      return r.description
        ? t("plTx.src.entryNote", { note: r.description })
        : t("plTx.src.entry");
    case "day":
      if (r.counted_with?.length) {
        return t("plTx.src.countedWith", { days: dayListText(r.counted_with) });
      }
      return r.book === "store" ? t("plTx.src.dayStore") : t("plTx.src.dayMsb");
    case "service":
      return t("plTx.src.service");
    case "money_order_charges":
      return tn("plTx.src.moCharges", Number(r.item_kind) || 0, fmtNumber);
    case "returned_checks":
      return t("plTx.src.returnedChecks");
    case "typed":
      return t("plTx.src.typed");
    case "ach":
      return r.description
        ? t("plTx.src.achNote", { company: r.item_kind, note: r.description })
        : t("plTx.src.ach", { company: r.item_kind });
  }
}

export function PLTransactions({
  year, month, labels,
}: {
  year: number;
  month: number;
  /** The store's own name per P&L line. */
  labels: Record<string, string>;
}) {
  const tr = useT();
  const url = useUrlFilterState(
    { view: "", line: "", source: "", q: "" },
    { pageSizeKey: "pl-transactions" },
  );
  const { params, setParam } = url;
  // One line's rows are listed whole, counted or not (its links).
  const picked = VIEWS.some((v) => v.view === params.view) ? params.view : "";
  const view = (picked || (params.line ? "all" : "in_pl")) as PLTransactionView;
  const filters: PLTransactionFilters = {
    view,
    line: params.line,
    source: params.source as PLTransactionFilters["source"],
    q: params.q.length >= 2 ? params.q : "",
    page: url.page,
    per_page: url.perPage,
  };
  const list = usePLTransactions(year, month, filters, true);
  // Putting a daily entry on another line edits the P&L, not the bank.
  const canMove = hasPermission("monthly", "update");
  const [accepting, setAccepting] = useState(false);
  const refresh = useRefreshBank();
  const toast = useToast();
  const data = list.data;
  const targets = useMemo(() => data?.entry_targets ?? [], [data]);
  const targetLabels = useMemo(
    () => new Map(targets.map((x) => [x.slug, x.label])), [targets],
  );

  /** "Accept" one entry's suggestion, or every one ("Accept all"). */
  const accept = useCallback(async (entryIds: number[] = []) => {
    setAccepting(true);
    try {
      const res = await acceptPLSuggestions(year, month, entryIds);
      toast({
        message: tn("plTx.accepted", res.accepted, fmtNumber),
        tone: res.accepted ? "success" : "info",
      });
      refresh();
    } catch (e) {
      toast({ message: apiErrorMessage(e, t("plTx.acceptFailed")), tone: "error" });
    } finally {
      setAccepting(false);
    }
  }, [year, month, toast, refresh]);

  const columns = useMemo<DataColumn<PLTransactionRow>[]>(() => {
    return [
      {
        key: "day", header: tr("plTx.colDay"),
        render: (r) => (
          <span className={styles.day}>
            {r.day ? formatDate(r.day) : tr("plTx.wholeMonth")}
          </span>
        ),
        csv: (r) => (r.day ? csvDate(r.day) : ""),
      },
      {
        key: "description", header: tr("plTx.colDescription"),
        render: (r) => (
          <span className={styles.description}>
            <span>{plSourceText(r)}</span>
            {r.txn_id != null && (
              <span className={styles.sub}>
                {r.account_label && `${r.account_label} · `}
                <AppLink to={reconcileLink(r)}>{tr("plTx.inReconcile")}</AppLink>
              </span>
            )}
          </span>
        ),
        csv: (r) => plSourceText(r),
      },
      {
        key: "line", header: tr("plTx.colLine"),
        render: (r) => {
          if (r.entry_id != null && canMove && ENTRY_KIND_LINES[r.item_kind]) {
            const entryId = r.entry_id;
            const own = ENTRY_KIND_LINES[r.item_kind];
            const suggested = !r.entry_category && r.suggested_slug && r.txn_id == null
              ? targetLabels.get(r.suggested_slug) : undefined;
            return (
              <>
              {suggested && (
                <span className={styles.suggestion}>
                  <span title={tr("plTx.suggestedEntry")}>
                    {tr("plTx.suggested", { category: suggested })}
                  </span>
                  <Button
                    size="sm" tone="secondary" disabled={accepting}
                    onClick={() => { void accept([entryId]); }}
                  >
                    {tr("plTx.accept")}
                  </Button>
                </span>
              )}
              <EntryLineSelect
                value={r.entry_category}
                ownLine={monthlyLineName(own, labels[own])}
                targets={targets}
                label={tr("plTx.entryLineFor", { entry: plSourceText(r) })}
                onPick={async (slug) => {
                  try {
                    await setEntryCategory(entryId, slug);
                    refresh();
                  } catch (e) {
                    toast({ message: apiErrorMessage(e, t("plTx.entryFailed")), tone: "error" });
                  }
                }}
              />
              </>
            );
          }
          return r.line
            ? monthlyLineName(r.line, labels[r.line])
            : <span className={styles.sub}>{tr("plTx.noLine")}</span>;
        },
        csv: (r) => (r.line ? monthlyLineName(r.line, labels[r.line]) : ""),
      },
      {
        key: "status", header: tr("plTx.colStatus"),
        render: (r) => (
          <Pill tone={STATUS[r.status].tone}>{tr(STATUS[r.status].label)}</Pill>
        ),
        csv: (r) => tr(STATUS[r.status].label),
      },
      {
        key: "amount", header: tr("plTx.colAmount"), align: "right",
        render: (r) => (
          <span className={r.counted ? styles.amount : styles.amountMuted}>
            {fmtMoney2(r.amount)}
          </span>
        ),
        csv: (r) => csvMoney(r.amount),
      },
    ];
  }, [
    tr, refresh, canMove, labels, accept, accepting, targets, targetLabels, toast,
  ]);

  const toReview = data?.counts.review ?? 0;

  return (
    <div className={styles.wrap}>
      {data && (
        <p className={styles.banner} data-testid="pl-completeness">
          {toReview > 0 ? (
            <AppLink to="/bank-transactions">
              {tn("plTx.toReview", toReview, fmtNumber)}
            </AppLink>
          ) : (
            <Pill tone="accent" dot>{tr("plTx.allReviewed")}</Pill>
          )}
          {canMove && data.suggested > 0 && (
            <Button
              size="sm" busy={accepting} disabled={accepting}
              onClick={() => { void accept(); }}
            >
              {tn("plTx.acceptAll", data.suggested, fmtNumber)}
            </Button>
          )}
          <span>
            {tr("plTx.daysEntered", {
              days: fmtNumber(data.days_entered),
              of: fmtNumber(data.days_in_month),
            })}
          </span>
        </p>
      )}

      <TabsBar>
        {VIEWS.map((v) => (
          <TabsButton
            key={v.view}
            active={view === v.view}
            onClick={() => setParam("view", v.view)}
          >
            {tr(v.label, { count: data ? fmtNumber(data.counts[v.view]) : "—" })}
          </TabsButton>
        ))}
      </TabsBar>

      <DataTable
        toolbar={(
          <div className={styles.toolbar}>
            <Input
              type="search"
              aria-label={tr("plTx.search")}
              placeholder={tr("plTx.search")}
              value={url.draft.q ?? params.q}
              onChange={(e) => url.debounced("q", e.target.value)}
            />
            <Select
              aria-label={tr("plTx.line")}
              value={params.line}
              onChange={(e) => setParam("line", e.target.value)}
            >
              <option value="">{tr("plTx.anyLine")}</option>
              {MONTHLY_LINES.filter((l) => l.key !== "cash_carry_forward").map((l) => (
                <option key={l.key} value={l.key}>
                  {monthlyLineName(l.key, labels[l.key])}
                </option>
              ))}
            </Select>
            <Select
              aria-label={tr("plTx.source")}
              value={params.source}
              onChange={(e) => setParam("source", e.target.value)}
            >
              <option value="">{tr("plTx.anySource")}</option>
              <option value="bank">{tr("plTx.sourceBank")}</option>
              <option value="daily">{tr("plTx.sourceDaily")}</option>
              <option value="other">{tr("plTx.sourceOther")}</option>
            </Select>
          </div>
        )}
        columns={columns}
        rows={data?.rows}
        rowKey={(r) => r.key}
        rowClassName={(r) => (r.counted ? undefined : styles.notCounted)}
        isLoading={list.isLoading}
        isError={list.isError}
        error={list.error}
        onRetry={() => { void list.refetch(); }}
        emptyTitle={tr("plTx.empty")}
        page={data && {
          page: data.page,
          totalPages: data.total_pages,
          total: data.total,
          onPage: url.setPage,
          perPage: url.perPage,
          onPerPage: url.setPerPage,
        }}
        exportCsv={{
          filename: `pl-transactions-${year}-${String(month).padStart(2, "0")}`,
          fetchPage: (page, perPage) => fetchPLTransactions(year, month, {
            ...filters, page, per_page: perPage,
          }),
        }}
      />
    </div>
  );
}

/** The expense line a daily entry counts on: its own (first), or one
 *  of the store's expense lines and categories. Saves on pick. */
function EntryLineSelect({
  value, ownLine, targets, label, onPick,
}: {
  value: string;
  ownLine: string;
  targets: PLEntryTarget[];
  label: string;
  onPick: (slug: string) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const known = value === "" || targets.some((x) => x.slug === value);
  return (
    <Select
      value={value} aria-label={label} disabled={busy}
      className={styles.entrySelect}
      onChange={(e) => {
        setBusy(true);
        void onPick(e.target.value).finally(() => setBusy(false));
      }}
    >
      <option value="">{t("plTx.ownLine", { line: ownLine })}</option>
      {!known && <option value={value}>{value}</option>}
      {targets.map((x) => (
        <option key={x.slug} value={x.slug}>{x.label}</option>
      ))}
    </Select>
  );
}
