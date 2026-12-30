import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  deleteExpense, refreshExpenses, useExpenses, type Expense, type ExpenseSection,
  type SavedExpense,
} from "../api/expenses";
import { canDo } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { csvMoney } from "../lib/csv";
import {
  csvDate, formatDayLabel, formatMonthYear, monthName, monthRangeIso, todayIso,
} from "../lib/datetime";
import { HOW_PAID, expenseName, howPaid } from "../lib/expenses";
import { fmtMoney2 } from "../lib/formatters";
import { useBookMonth } from "../lib/useBookMonth";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Button, Card, ConfirmDelete, DataTable, ErrorState, Field, InfoTip, Input,
  KpiCard, KpiGrid, PageHeader, PageShell, PageSkeleton, RowActions, Section,
  Select, type DataColumn,
} from "../components/ui";
import { ExpenseForm } from "../components/ExpenseForm";
import { PageCrumbs } from "../components/PageCrumbs";
import { StoreBookMonthStepper } from "../components/StoreBookMonthStepper";
import { StoreBookTabs } from "../components/StoreBookTabs";
import { useT, type Translate } from "../i18n";
import { navWord } from "../i18n/navWords";
import styles from "./StoreBookExpenses.module.css";

// /app/store-book/expenses — the Daily book's Expenses tab (owner,
// 2026-12-30: an expense is typed on the daily entry, never on the
// P&L). What the store paid by check, bank, card or cash that is not
// the register's, and what it earned outside the register. It counts on
// the Retail P&L by itself and never moves a day's over / short: cash
// that left the register is the day's own. The rules and every case:
// `api/Modules/RetailPL/SCENARIOS.md`.

const nameOf = (r: Expense) => expenseName(r.slug, r.name);
const money = (cents: number) => fmtMoney2(cents / 100);
const total = (rows: Expense[]) => rows.reduce((sum, r) => sum + r.amount_cents, 0);

function columns(
  t: Translate, section: ExpenseSection,
  onEdit: (r: Expense) => void, onDelete: (r: Expense) => void,
): DataColumn<Expense>[] {
  return [
    {
      key: "date", header: t("exp.date"),
      render: (r) => <span className="ds-mono">{formatDayLabel(r.day)}</span>,
      csv: (r) => csvDate(r.day),
    },
    {
      key: "name", header: t(section === "expense" ? "exp.viewTitle" : "exp.col.income"),
      render: (r) => <strong>{nameOf(r)}</strong>, csv: nameOf,
    },
    {
      key: "how", header: t("exp.col.how"),
      render: (r) => howPaid(r.paid_by),
      csv: (r) => (r.paid_by ? howPaid(r.paid_by) : ""),
    },
    { key: "note", header: t("exp.note"), render: (r) => r.note || "—", csv: (r) => r.note },
    {
      key: "amount", header: t("exp.amount"), align: "right",
      render: (r) => <span className="ds-mono">{money(r.amount_cents)}</span>,
      csv: (r) => csvMoney(r.amount_cents / 100),
    },
    // Edit stands on the row too (the picture the owner approved,
    // 2026-12-30): a first-time person must see a mistake can be put right.
    ...(canDo("expenses.update") || canDo("expenses.delete") ? [{
      key: "actions", header: "", align: "right" as const,
      render: (r: Expense) => (
        <RowActions title={nameOf(r)} actions={[
          { label: t("common.edit"), perm: "expenses.update", onClick: () => onEdit(r) },
          {
            label: t("common.delete"), tone: "danger",
            perm: "expenses.delete", onClick: () => onDelete(r),
          },
        ]} />
      ),
    }] : []),
  ];
}

export default function StoreBookExpenses() {
  const t = useT();
  const client = useQueryClient();
  const book = useBookMonth();
  const { year, month } = book;
  const { data, isLoading, isError, error, refetch, isFetching } = useExpenses(year, month);
  const filters = useUrlFilterState({ q: "", category: "", paid: "" });
  const [open, setOpen] = useState<{ section: ExpenseSection; row: Expense | null } | null>(null);
  const [deleting, setDeleting] = useState<Expense | null>(null);

  const expenses = (data?.rows ?? []).filter((r) => r.section === "expense");
  const income = (data?.rows ?? []).filter((r) => r.section === "income");
  const { q, category: asked, paid } = filters.params;
  // The names of this month, and the one a link asks for. One nobody
  // knows (deleted, and nothing on it this month) filters nothing: the
  // box could only say "All" over a list with rows missing.
  const names = new Map(expenses.map((r) => [r.slug, nameOf(r)]));
  const known = data?.options.find((o) => o.section === "expense" && o.slug === asked);
  if (known) names.set(known.slug, expenseName(known.slug, known.name));
  const category = names.has(asked) ? asked : "";
  const needle = q.trim().toLowerCase();
  const shows = (r: Pick<Expense, "slug" | "name" | "note" | "paid_by">) => (
    (!needle || expenseName(r.slug, r.name).toLowerCase().includes(needle)
      || r.note.toLowerCase().includes(needle))
    && (!category || r.slug === category)
    && (!paid || r.paid_by === paid)
  );
  const found = expenses.filter(shows);
  const filtering = Boolean(needle || category || paid);
  const named = [...names].sort((a, b) => a[1].localeCompare(b[1]));

  // A new one starts on today at the store, or on the last day of
  // another month that is shown.
  const { from, to } = monthRangeIso(year, month);
  const today = todayIso();
  const newDay = today >= from && today <= to ? today : to;

  /** The list shows the month the money went to, without a filter that
   *  would hide it: nothing a person just typed is out of sight. */
  function saved(row: SavedExpense) {
    setOpen(null);
    refreshExpenses(client);
    const hidden = row.section === "expense" && !shows(row);
    if (hidden || row.day < from || row.day > to) {
      book.goTo(
        Number(row.day.slice(0, 4)), Number(row.day.slice(5, 7)),
        hidden ? ["q", "category", "paid"] : [],
      );
    }
  }

  const add = (section: ExpenseSection) => (
    <Button
      perm="expenses.create" tone={section === "expense" ? "primary" : "secondary"}
      // The popup needs the store's names, which come with the list.
      disabled={!data}
      onClick={() => setOpen({ section, row: null })}
    >
      {t(section === "expense" ? "exp.add" : "exp.addIncome")}
    </Button>
  );
  const list = (section: ExpenseSection, rows: Expense[]) => {
    const edit = (row: Expense) => setOpen({ section, row });
    return {
      rows, columns: columns(t, section, edit, setDeleting),
      rowKey: (r: Expense) => r.id,
      onRowClick: edit,
      rowLabel: (r: Expense) => t("exp.openNamed", { name: nameOf(r), amount: money(r.amount_cents) }),
    };
  };
  const mayAdd = canDo("expenses.create");
  const inMonth = { month: monthName(month) };

  return (
    <PageShell>
      <PageCrumbs under="/store-book" current={t("sb.tab.expenses")} />
      <PageHeader
        title={navWord("Daily book")}
        subtitle={formatMonthYear(year, month)}
        actions={<><StoreBookMonthStepper book={book} />{add("expense")}</>}
      />
      <StoreBookTabs />
      <p className={styles.about}>{t("exp.about")}</p>

      {isLoading && <PageSkeleton header={false} />}
      {isError && !data && (
        <ErrorState
          message={apiErrorMessage(error, t("exp.loadFailed"))}
          onRetry={() => { void refetch(); }} busy={isFetching}
        />
      )}
      {data && (
        <>
          {data.rows.length > 0 && (
            <KpiGrid>
              <KpiCard
                label={<>{t("exp.total")} <InfoTip text={t("exp.totalTip")} /></>}
                value={money(total(expenses))}
              />
              <KpiCard label={t("exp.totalIncome")} value={money(total(income))} />
            </KpiGrid>
          )}
          <Card>
            <DataTable
              {...list("expense", found)}
              // A month with nothing has nothing to look through.
              toolbar={expenses.length > 0 && (
                <>
                  <Field label={t("transfer.search")}>
                    <Input
                      type="search"
                      value={filters.draft.q ?? q}
                      onChange={(e) => filters.debounced("q", e.target.value)}
                      placeholder={t("exp.searchPlaceholder")}
                    />
                  </Field>
                  <Field label={t("exp.viewTitle")}>
                    <Select value={category} onChange={(e) => filters.setParam("category", e.target.value)}>
                      <option value="">{t("pb.all")}</option>
                      {named.map(([slug, name]) => <option key={slug} value={slug}>{name}</option>)}
                    </Select>
                  </Field>
                  <Field label={t("exp.col.how")}>
                    <Select value={paid} onChange={(e) => filters.setParam("paid", e.target.value)}>
                      <option value="">{t("pb.all")}</option>
                      {HOW_PAID.map((h) => <option key={h.value} value={h.value}>{t(h.label)}</option>)}
                    </Select>
                  </Field>
                </>
              )}
              emptyTitle={filtering && expenses.length > 0
                ? t("exp.noMatches") : t("exp.empty", inMonth)}
              emptyBody={expenses.length === 0 && mayAdd ? t("exp.emptyBody") : undefined}
              emptyCta={expenses.length === 0 && add("expense")}
              exportCsv={{ filename: "expenses", allRows: found }}
            />
          </Card>
          <Section title={t("exp.income")} actions={add("income")}>
            <Card>
              <DataTable
                {...list("income", income)}
                emptyTitle={t("exp.emptyIncome", inMonth)}
                emptyBody={mayAdd ? t("exp.emptyIncomeBody") : undefined}
                exportCsv={{ filename: "other-income", allRows: income }}
              />
            </Card>
          </Section>
        </>
      )}

      {open && data && (
        <ExpenseForm
          key={open.row?.id ?? open.section}
          section={open.section} row={open.row} options={data.options} day={newDay}
          readOnly={open.row != null && !canDo("expenses.update")}
          onClose={() => setOpen(null)} onSaved={saved}
          onRefused={() => refreshExpenses(client)}
        />
      )}
      <ConfirmDelete
        item={deleting}
        title={(r) => t("exp.deleteTitle", { name: nameOf(r), amount: money(r.amount_cents) })}
        message={() => t("exp.deleteBody")}
        run={(r) => deleteExpense(r.id)}
        done={(r) => t("exp.deleted", { name: nameOf(r) })}
        failed={t("exp.deleteFailed")}
        onDone={() => refreshExpenses(client)}
        onClose={() => setDeleting(null)}
      />
    </PageShell>
  );
}
