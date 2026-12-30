import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import {
  categoryLabels,
  dailyBookSlugs,
  fetchBankTransactions,
  runMatching,
  syncBankTransactions,
  useBankAccounts,
  useBankCategories,
  useBankTransactions,
  usePossibleDoubles,
  useRefreshBank,
  type BankCategories,
  type BankTransactionFilters,
  type BankTransactionRow,
} from "../api/bankSync";
import { BankCategoryCell } from "../components/BankCategoryCell";
import { BankCategoryOptions } from "../components/BankCategoryOptions";
import { BankRuleFromRow } from "../components/BankRuleFromRow";
import {
  ButtonLink, Card, Checkbox, DataTable, DateInput, Disclosure, Empty, Field, Input,
  monoStyle, PageHeader, PageShell, RowActions, Select, TabsBar, TabsButton, useToast,
  type DataColumn, type DataTableProps,
} from "../components/ui";
import { useSessionStatus } from "../api/account";
import { useAchSetup } from "../api/batches";
import { BatchesTable } from "../components/BatchesTable";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { hasPermission } from "../lib/permissions";
import { getCurrentIdentity } from "../lib/auth";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { csvDate, formatDate } from "../lib/datetime";
import { csvMoney } from "../lib/csv";
import styles from "./BankTransactions.module.css";
import { PageCrumbs } from "../components/PageCrumbs";
import { AnswerCell, ExpectedTable, LastTimeForAll, NextStep, RowPanel } from "../components/ReconcileParts";
import { answerCsv, reasonText } from "../lib/reconcile";
import { DismissBeforeDialog, DismissTicked, PossibleDoublesDialog, PossibleDoublesNotice } from "./BankMatching";
import { canDismissRow, doublesCount } from "../lib/bankMatching";
import { tn, useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// Reconcile at /app/bank-transactions (owner, 2026-12-16: "make it
// simple for a new user"; BankSync INVARIANTS "One engine"). Every
// bank row gets one answer from the server; the app answers most of
// them, and a person sees only what it cannot:
//
//   * Needs you (the default, the bell's count): each row asks ONE
//     question in plain words, with the one or two answers that settle
//     it right on the row ("What to do", ReconcileParts `NextStep`):
//     an ACH pull off the daily book, money typed already, money not
//     on the books, money nothing recognised (pick a category; "Make
//     a rule" = always do this);
//   * Done: everything answered, by the daily book match, an ACH pull,
//     a rule or a person; a row opens to undo it;
//   * Waiting for the bank: on the books, no bank row yet;
//   * ACH batches: the record of every batch (owner, 2026-12-23), for
//     someone who may read them, in a store with money services.
//
// Search and the account stay on top; the other filters sit under
// "More filters". Sync leads the header; the rest (Check again,
// possibly counted twice, dismiss before a date, bank rules,
// accounts) sits in its menu.

/** The page's tabs, in order. The URL keeps "" for the default tab so
 *  a plain link (the bell's) opens Needs you; an old `?tab=all` link
 *  lands there too. */
const TABS = [
  { slug: "", label: "reconcile.tabNeedsYou", count: "to_reconcile_count" },
  { slug: "reconciled", label: "reconcile.tabDone", count: "reconciled_count" },
  { slug: "expected", label: "reconcile.tabWaiting", count: "expected_count" },
  { slug: "batches", label: "reconcile.tabBatches", count: null },
] as const;

function tabFilter(slug: string): BankTransactionFilters["tab"] {
  return slug === "reconciled" ? "reconciled" : "to_reconcile";
}

export default function BankTransactions() {
  const identity = getCurrentIdentity();
  const accounts = useBankAccounts();
  const categories = useBankCategories();
  const refreshBank = useRefreshBank();
  const navigate = useNavigate();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const t = useT();
  const [busy, setBusy] = useState<"sync" | "check" | null>(null);
  const [ruleFor, setRuleFor] = useState<BankTransactionRow | null>(null);
  const [doublesOpen, setDoublesOpen] = useState(false);
  const [beforeOpen, setBeforeOpen] = useState(false);

  // Filters, page, sort in the URL; search as you type (300ms, two
  // characters) like every list — CLAUDE.md "Table search UX".
  const url = useUrlFilterState({
    posted_from: "", posted_to: "", account_id: "", category_slug: "",
    sign: "", q: "", tab: "",
    // Named so a tab switch can drop them: the ACH batches tab sorts
    // by its own columns under the same URL keys.
    sort: "", dir: "",
  }, {
    pageSizeKey: "bank-transactions",
    defaultSort: { key: "posted", direction: "desc" },
  });
  const { params, setParam, setParams } = url;
  const features = useSessionStatus().data?.features;
  const withBatches = hasPermission("batches", "read")
    && (features == null || features.includes("module_money_services"));
  const tabs = TABS.filter((x) => x.slug !== "batches" || withBatches);
  const tab = tabs.some((x) => x.slug === params.tab) ? params.tab : "";

  const filters: BankTransactionFilters = {
    posted_from:        params.posted_from,
    posted_to:          params.posted_to,
    account_id:         params.account_id,
    category_slug:      params.category_slug,
    sign:               params.sign as "" | "credit" | "debit",
    q:                  params.q.length >= 2 ? params.q : "",
    tab:                tabFilter(tab),
    // On the batches tab these belong to its own list.
    sort:               tab === "batches" ? "posted" : url.sort?.key,
    dir:                tab === "batches" ? "desc" : url.sort?.direction,
    page:               tab === "batches" ? 1 : url.page,
    per_page:           url.perPage,
  };

  const txns = useBankTransactions(filters);
  const matching = Boolean(txns.data?.matching_enabled);
  const doubles = usePossibleDoubles(matching);
  const doubleCount = doublesCount(doubles.data);
  const ach = useAchSetup(hasPermission("batches", "read"));
  const smallCents = Math.round((ach.data?.small_difference ?? 0) * 100);
  const showExpected = tab === "expected";
  const needsYou = tab === "";
  const [ticked, setTicked] = useState<number[]>([]);
  const moreFilters = [
    params.category_slug, params.sign, params.posted_from, params.posted_to,
  ].filter(Boolean).length;

  if (identity?.store_id == null) {
    return (
      <PageShell>
        <PageHeader title={navWord("Reconcile")} />
        <Empty>{t("bankTxn.signInAdmin")}</Empty>
      </PageShell>
    );
  }

  const groups     = categories.data?.groups;

  async function sync() {
    setBusy("sync");
    try {
      const r = await syncBankTransactions();
      toast({ message: tn("bankTxn.synced", r.new_rows, fmtNumber), tone: "success" });
      refreshBank();
    } catch (err) {
      toastApiError(err, t("bankTxn.syncFailed"));
    } finally {
      setBusy(null);
    }
  }

  async function checkAgain() {
    setBusy("check");
    try {
      const r = await runMatching();
      toast({
        message: r.matched ? tn("match.matchedToast", r.matched, fmtNumber) : t("match.nothingNew"),
        tone: "success",
      });
      refreshBank();
    } catch (err) {
      toastApiError(err, t("match.matchFailed"));
    } finally {
      setBusy(null);
    }
  }

  return (
    <PageShell>

      <PageCrumbs />

      <PageHeader
        title={navWord("Reconcile")}
        tip={t("reconcile.subtitle")}
        actions={
          <RowActions
            label={t("reconcile.more")}
            actions={[
              {
                label: busy === "sync" ? t("bankTxn.syncing") : t("bankTxn.sync"),
                tone: "primary", busy: busy === "sync", disabled: busy !== null,
                onClick: () => { void sync(); },
              },
              {
                label: t("reconcile.checkAgain"), perm: "bank_sync.update",
                hidden: !matching, busy: busy === "check", disabled: busy !== null,
                onClick: () => { void checkAgain(); },
              },
              {
                label: t("reconcile.doubles", { count: fmtNumber(doubleCount) }),
                hidden: doubleCount === 0,
                onClick: () => setDoublesOpen(true),
              },
              {
                label: t("match.dismissBefore"), perm: "bank_dismiss.update",
                hidden: !matching,
                onClick: () => setBeforeOpen(true),
              },
              { label: t("bankTxn.rules"), onClick: () => navigate("/bank/rules") },
              { label: t("bankTxn.manageAccounts"), onClick: () => navigate("/bank") },
            ]}
          />
        }
      />

      <Card>
        <TabsBar
          tip={t(tab === "batches" ? "reconcile.batchesHelp"
            : showExpected ? "reconcile.expectedHelp"
              : needsYou ? "reconcile.needsYouHelp" : "reconcile.doneHelp")}
        >
          {tabs.map((x) => (
            <TabsButton
              key={x.slug}
              active={tab === x.slug}
              onClick={() => { setTicked([]); setParams({ tab: x.slug, sort: "", dir: "" }); }}
            >
              {t(x.label, {
                count: txns.data && x.count ? fmtNumber(txns.data[x.count] ?? 0) : "—",
              })}
            </TabsButton>
          ))}
        </TabsBar>

        {tab === "batches" ? (
          <>
            <div className={styles.notice}>
              <ButtonLink to="/batches/new" tone="secondary" size="sm">
                {t("batch.newButton")}
              </ButtonLink>
            </div>
            <BatchesTable />
          </>
        ) : showExpected ? <ExpectedTable /> : (
        <>
        {needsYou && matching && (
          <div className={styles.notice}><PossibleDoublesNotice /></div>
        )}
        <div className="ds-filter-bar">
          <Field label={t("bankTxn.search")}>
            <Input
              type="search"
              value={url.draft.q ?? params.q}
              placeholder={t("bankTxn.searchPh")}
              onChange={(e) => url.debounced("q", e.target.value)}
            />
          </Field>
          <Field label={t("bankTxn.account")}>
            <Select
              value={filters.account_id ?? ""}
              onChange={(e) => setParam("account_id", e.target.value)}
            >
              <option value="">{t("bankTxn.allAccounts")}</option>
              {accounts.data?.rows.map((a) => (
                <option key={a.id} value={a.id}>{a.label}</option>
              ))}
            </Select>
          </Field>
          {needsYou && <LastTimeForAll rows={txns.data?.rows} />}
          <DismissTicked ticked={ticked} onClearTicked={() => setTicked([])} />
        </div>
        <Disclosure
          defaultOpen={moreFilters > 0}
          summary={moreFilters > 0
            ? t("reconcile.moreFiltersOn", { count: fmtNumber(moreFilters) })
            : t("reconcile.moreFilters")}
        >
          <div className="ds-filter-bar">
            <Field label={t("bankTxn.category")}>
              <Select
                value={filters.category_slug ?? ""}
                onChange={(e) => setParam("category_slug", e.target.value)}
              >
                <option value="">{t("bankTxn.anyCategory")}</option>
                <BankCategoryOptions
                  groups={groups} current={filters.category_slug}
                  labels={categoryLabels(categories.data)}
                />
              </Select>
            </Field>
            <Field label={t("bankTxn.sign")}>
              <Select
                value={filters.sign ?? ""}
                onChange={(e) => setParam("sign", e.target.value as "credit" | "debit" | "")}
              >
                <option value="">{t("bankTxn.any")}</option>
                <option value="credit">{t("bankTxn.credit")}</option>
                <option value="debit">{t("bankTxn.debit")}</option>
              </Select>
            </Field>
            <Field label={t("bankTxn.from")}>
              <DateInput
                value={filters.posted_from ?? ""}
                onChange={(e) => setParam("posted_from", e.target.value)}
              />
            </Field>
            <Field label={t("bankTxn.to")}>
              <DateInput
                value={filters.posted_to ?? ""}
                onChange={(e) => setParam("posted_to", e.target.value)}
              />
            </Field>
          </div>
        </Disclosure>

        <TxnTable
          rows={txns.data?.rows}
          categories={categories.data}
          matching={matching}
          needsYou={needsYou}
          smallCents={smallCents}
          ticked={ticked}
          onTick={(id, on) =>
            setTicked((t) => (on ? [...t, id] : t.filter((x) => x !== id)))}
          onMakeRule={setRuleFor}
          isLoading={txns.isLoading} isError={txns.isError} error={txns.error}
          onRetry={() => { void txns.refetch(); }}
          sort={url.sort}
          page={txns.data && {
            page: txns.data.page,
            totalPages: txns.data.total_pages,
            total: txns.data.total,
            onPage: url.setPage,
            perPage: url.perPage,
            onPerPage: url.setPerPage,
            leading: (
              <span className={styles.pagerLead}>
                {t("bankTxn.pageTotal")}{" "}
                <span style={monoStyle}>
                  {fmtMoney2(txns.data.page_total_cents / 100)}
                </span>
              </span>
            ),
          }}
          exportCsv={{
            filename: "bank-transactions",
            fetchPage: (page, perPage) => fetchBankTransactions({
              ...filters, page, per_page: perPage,
            }),
          }}
        />
        </>
        )}
      </Card>

      <BankRuleFromRow row={ruleFor} onClose={() => setRuleFor(null)} />
      <PossibleDoublesDialog open={doublesOpen} onClose={() => setDoublesOpen(false)} />
      <DismissBeforeDialog open={beforeOpen} onClose={() => setBeforeOpen(false)} />
    </PageShell>
  );
}

function TxnTable({
  rows, categories, matching, needsYou, smallCents, ticked, onTick, onMakeRule, ...table
}: {
  rows: BankTransactionRow[] | undefined;
  categories: BankCategories | undefined;
  /** The store has bank matching on (ticks to dismiss). */
  matching: boolean;
  /** Needs you: "What to do" instead of the category and answer. */
  needsYou: boolean;
  smallCents: number;
  ticked: number[];
  onTick: (id: number, on: boolean) => void;
  onMakeRule: (row: BankTransactionRow) => void;
} & Pick<
  DataTableProps<BankTransactionRow>,
  "isLoading" | "isError" | "error" | "onRetry" | "sort" | "page" | "exportCsv"
>) {
  const refresh = useRefreshBank();
  const t = useT();
  const groups = categories?.groups;
  const labels = useMemo(() => categoryLabels(categories), [categories]);
  const bookable = useMemo(() => dailyBookSlugs(groups), [groups]);
  const columns = useMemo<DataColumn<BankTransactionRow>[]>(() => {
    const canDismiss = matching && hasPermission("bank_dismiss", "update");
    const tickColumn: DataColumn<BankTransactionRow>[] = canDismiss ? [{
      key: "tick", header: t("bankTxn.select"),
      render: (r) => canDismissRow(r) ? (
        <Checkbox
          aria-label={t("bankTxn.tickAria", { desc: r.description || t("bankTxn.transaction") })}
          checked={ticked.includes(r.id)}
          onChange={(v) => onTick(r.id, v)}
        />
      ) : null,
    }] : [];
    // Needs you: the row's one question and its answers. Done: the
    // category and the one answer the row got.
    const answerColumns: DataColumn<BankTransactionRow>[] = needsYou ? [{
      key: "step", header: t("reconcile.whatToDo"),
      render: (r) => (
        <NextStep
          row={r} groups={groups} labels={labels} bookable={bookable}
          smallCents={smallCents} onChanged={refresh} onMakeRule={() => onMakeRule(r)}
        />
      ),
      csv: (r) => reasonText(r),
    }] : [
      {
        key: "category", header: t("bankTxn.category"), sortKey: "category",
        render: (r) => (
          <BankCategoryCell
            row={r}
            groups={groups}
            labels={labels}
            bookable={bookable}
            onChanged={refresh}
            onMakeRule={() => onMakeRule(r)}
          />
        ),
        csv: (r) => (r.category_slug ? labels.get(r.category_slug) ?? r.category_slug : ""),
      },
      {
        key: "answer", header: t("reconcile.whatItIs"),
        render: (r) => <AnswerCell row={r} />,
        csv: (r) => answerCsv(r),
      },
    ];
    return [
      ...tickColumn,
      {
        key: "posted", header: t("bankTxn.posted"), sortKey: "posted", sortFirst: "desc",
        render: (r) => <span className={styles.dateCell}>{formatDate(r.posted_at)}</span>,
        csv: (r) => csvDate(r.posted_at),
      },
      {
        key: "description", header: t("bankTxn.description"), sortKey: "description",
        render: (r) => r.description || "—",
        csv: (r) => r.description,
      },
      {
        key: "account", header: t("bankTxn.account"),
        render: (r) => (
          <span className={styles.accountCell}>
            {r.account_label || t("bankTxn.accountN", { id: r.account_id })}
          </span>
        ),
        csv: (r) => r.account_label || t("bankTxn.accountN", { id: r.account_id }),
      },
      {
        key: "amount", header: t("bankTxn.amount"), align: "right", sortKey: "amount", sortFirst: "desc",
        render: (r) => (
          <span className={r.amount_cents > 0 ? styles.amountPos : styles.amountNeutral}>
            {r.amount_cents > 0 ? "+" : ""}{fmtMoney2(r.amount)}
          </span>
        ),
        csv: (r) => csvMoney(r.amount),
      },
      ...answerColumns,
    ];
  }, [
    refresh, groups, labels, bookable, onMakeRule,
    matching, needsYou, smallCents, ticked, onTick, t,
  ]);
  return (
    <DataTable
      {...table}
      columns={columns}
      rows={rows}
      rowKey={(r) => r.id}
      expandable={{
        label: (r) => t("reconcile.openRow", { desc: r.description || t("bankTxn.transaction") }),
        render: (r) => <RowPanel row={r} matching={matching} />,
      }}
      emptyTitle={t(needsYou ? "reconcile.needsYouEmpty" : "bankTxn.empty")}
    />
  );
}
