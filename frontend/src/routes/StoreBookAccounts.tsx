import { useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  saveStoreBookAccounts, useStoreBookAccounts,
  type StoreBookAccountDepartment, type StoreBookAccounts,
} from "../api/storebook";
import { canDo } from "../lib/access";
import { ApiError, apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { groupOfType } from "../lib/departmentTypes";
import { useSessionStatus } from "../api/account";
import { useDepartmentTypes, useMissingDepartmentNumbers } from "../api/dayclose";
import { formatDayLabel } from "../lib/datetime";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import {
  IN, MERCHANDISE, NONE, OUT, isLine, lineGroups, lineNaming, sideOf,
  usualEffect, waitingDepartments,
  type LineGroup,
} from "../lib/storeBookLines";
import { useAddPopup } from "../lib/useAddPopup";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import {
  Alert, Button, ButtonLink, Card, Disclosure, EmptyState, ErrorState, Field,
  FormActions, Input, PageHeader, PageShell, PageSkeleton,
  Pill, SegmentedControl, Select, TabsBar, TabsButton,
  useToast,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { REGISTER_DAY_FLAG } from "../components/navConfig";
import ExpenseCategories from "../components/ExpenseCategories";
import { canNameExpenses } from "../lib/expenses";
import StoreBookLines from "../components/StoreBookLines";
import StoreBookSetupSteps from "../components/StoreBookSetupSteps";
import StoreBookPaymentTypes, {
  type PaymentTypeDrafts,
} from "../components/StoreBookPaymentTypes";
import { useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";
import styles from "./StoreBookAccounts.module.css";

// /app/account/chart-of-accounts — the chart of accounts.
//
// Where each register department shows on the Daily book: In, Out or
// not at all. In adds and Out subtracts by itself. One rule, shown
// on every row: a line is the sum of what is put on it. The server
// owns the arithmetic (`api/Modules/StoreBook/Services/accounts.py`);
// this page only turns one department's latest figure around its
// sign so the person sees what their choice does.
//
// A department goes to a daily book line, to MERCHANDISE (its sales
// stay in the register's tax report split, Taxable / Non tax) or to
// NONE (on no line). A person only ever says In, Out or Don't show
// (owner, 2026-12-24: "bs in mein dalna ha ya out mein ya nahi dalna"):
// In / Out makes a line of the department's own name on save, and one
// already on another line keeps it. "Don't show" for store goods is
// MERCHANDISE: they stay counted. What the register has no place for
// WAITS for that answer: those rows come first, with three buttons.
// A department's discounts and its refunds may go to lines of
// their own ("Discounts go to" / "Refunds go to", default "Leave in
// sales"; owner 2026-12-16): its sales line then holds the net sale
// less what was taken apart, so its lines still add up to the net.
//
// Four tabs (`?tab=payments`, `?tab=fields` and `?tab=categories`
// deep-link them): Departments (where each one goes), Payment types
// (what each register payment number is —
// components/StoreBookPaymentTypes.tsx), Custom fields (what the store
// adds to its Daily book — components/StoreBookLines.tsx; owner,
// 2026-12-29) and Expense categories (the names an expense is typed on
// — components/ExpenseCategories.tsx; owner, 2026-12-30). The first two
// need the register's day close and `chart_of_accounts.update`; each of
// the other two needs only its own box (Custom fields is off for every
// store until the platform turns it on). Each tab shows to who may use
// it.

type Choice = {
  line: string;
  effect: 1 | -1;
  // Where its discounts / refunds go; null = left in its sales.
  discount: string | null;
  refund: string | null;
};
type Show = "all" | "waiting" | "none";

const FIXED_SOURCE: Record<string, MessageKey> = {
  tax_report_taxed: "coa.fixed.tax_report_taxed",
  tax_report_untaxed: "coa.fixed.tax_report_untaxed",
  tax_collected: "coa.fixed.tax_collected",
  payment_types: "coa.fixed.payment_types",
  payouts: "coa.fixed.payouts",
  day_close: "coa.fixed.day_close",
};

const PROBLEM: Record<string, MessageKey> = {
  tax_split: "coa.problem.tax_split",
  departments: "coa.problem.departments",
  waiting: "coa.problem.waiting",
};

function sameChoice(a: Choice, b: Choice): boolean {
  // The effect only means something on a real line.
  return a.line === b.line && (!isLine(a.line) || a.effect === b.effect)
    && a.discount === b.discount && a.refund === b.refund;
}

/** A cents amount with its sign always written: +$497.00, -$120.00. */
function signedMoney(cents: number): string {
  return (cents > 0 ? "+" : "") + fmtMoney2(cents / 100);
}

type Tab = "departments" | "payments" | "fields" | "categories";
const TAB_WORDS: Record<Tab, MessageKey> = {
  departments: "coa.tab.departments",
  payments: "coa.tab.payments",
  fields: "coa.tab.fields",
  categories: "coa.tab.categories",
};

export default function StoreBookAccounts() {
  const t = useT();
  const toast = useToast();
  const queryClient = useQueryClient();
  // The register's day close switched off for this store. Not known yet
  // is not off: the server's 404 says it too.
  const features = useSessionStatus().data?.features;
  const feedOff = features != null && !features.includes(REGISTER_DAY_FLAG);
  const hasFeedTabs = canDo("chart_of_accounts.update") && !feedOff;
  const { data, isLoading, isError, error, refetch, isFetching } =
    useStoreBookAccounts(hasFeedTabs);
  const off = feedOff || (error instanceof ApiError && error.status === 404);

  // Only what the person changed and has not saved, by department.
  const [draft, setDraft] = useState<Record<number, Choice>>({});
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [show, setShow] = useState<Show>("all");
  const missingNumbers = useMissingDepartmentNumbers(canDo("departments.create"));
  const [params, setParams] = useSearchParams();
  const tabs: Tab[] = [
    ...(hasFeedTabs && !off ? ["departments", "payments"] as const : []),
    ...(canDo("custom_fields.update") ? ["fields"] as const : []),
    ...(canNameExpenses() ? ["categories"] as const : []),
  ];
  // A tab this person does not have opens the first one they do.
  const tab = tabs.find((k) => k === params.get("tab")) ?? tabs[0];
  const adding = useAddPopup("chart_of_accounts.update");
  function openTab(next: Tab) {
    setParams((prev) => {
      const out = new URLSearchParams(prev);
      if (next === tabs[0]) out.delete("tab");
      else out.set("tab", next);
      return out;
    }, { replace: true });
  }

  const lineNames = useMemo(
    () => (data ? lineNaming(data) : new Map<string, string>()), [data],
  );
  const groups = useMemo(
    () => (data ? lineGroups(data, lineNames) : []), [data, lineNames],
  );

  const departments = data?.departments ?? [];
  const saved = (d: StoreBookAccountDepartment): Choice => ({
    line: d.line, effect: d.effect,
    discount: d.discount_line, refund: d.refund_line,
  });
  const choiceOf = (d: StoreBookAccountDepartment): Choice =>
    draft[d.department_id] ?? saved(d);
  const isSaved = (d: StoreBookAccountDepartment) => {
    const choice = choiceOf(d);
    // "Don't show" is an answer, though it is on no line already.
    if (d.waiting) return draft[d.department_id] == null;
    return sameChoice(choice, saved(d));
  };

  const pending = departments.filter((d) => !isSaved(d));
  const dirty = pending.length > 0;
  const guard = useUnsavedGuard(dirty && !busy);

  // The Payment types tab's unsaved choices live here too, so moving
  // to another tab and back keeps them, and leaving asks first.
  const [payDraft, setPayDraft] = useState<PaymentTypeDrafts>({});
  const payDirty = (data?.payment_types ?? []).some((r) => {
    const d = payDraft[r.code];
    return d != null && (d.place !== r.place || d.name.trim() !== r.name);
  });
  const payGuard = useUnsavedGuard(payDirty);

  /** Show the server's answer, and let days already open in this tab
   *  fetch again: they hold figures worked out the old way. */
  function replaceData(next: StoreBookAccounts) {
    queryClient.setQueryData(
      ["storebook", "accounts", getCurrentIdentity()?.store_id], next,
    );
    void queryClient.invalidateQueries({ queryKey: ["storebook", "day"] });
    void queryClient.invalidateQueries({ queryKey: ["storebook", "month"] });
    void queryClient.invalidateQueries({ queryKey: ["retail-pl"] });
  }

  function choose(d: StoreBookAccountDepartment, next: Choice) {
    setSaveError(null);
    setDraft((prev) => ({ ...prev, [d.department_id]: next }));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!dirty || busy) return;
    setBusy(true);
    setSaveError(null);
    try {
      const next = await saveStoreBookAccounts({
        departments: pending.map((d) => {
          const choice = choiceOf(d);
          return {
            department_id: d.department_id,
            line: choice.line,
            effect: isLine(choice.line) ? choice.effect : 1,
            discount_line: choice.discount, refund_line: choice.refund,
          };
        }),
      });
      replaceData(next);
      setDraft({});
      toast({ message: t("coa.saved"), tone: "success" });
    } catch (err) {
      setSaveError(apiErrorMessage(err, t("coa.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  const addPayment = (
    <Button perm="chart_of_accounts.update" onClick={adding.show}>
      {t("pay.add")}
    </Button>
  );
  const top = (
    <>
      <PageCrumbs />
      <PageHeader
        title={navWord("Chart of accounts")}
        tip={tabs.includes("departments") ? t("coa.tip") : undefined}
        actions={tab === "payments" && data && addPayment}
      />
      {tabs.length > 0 && (
        <TabsBar tip={tab === "payments" ? t("pay.intro") : ""}>
          {tabs.map((k) => (
            <TabsButton key={k} active={k === tab} onClick={() => openTab(k)}>
              {t(TAB_WORDS[k])}
            </TabsButton>
          ))}
        </TabsBar>
      )}
    </>
  );

  if (tab === "fields") {
    return <PageShell>{top}<StoreBookLines /></PageShell>;
  }
  if (tab === "categories") {
    return <PageShell>{top}<ExpenseCategories /></PageShell>;
  }
  if (isLoading) {
    return <PageShell>{top}<PageSkeleton header={false} /></PageShell>;
  }
  if (isError || !data) {
    return (
      <PageShell>
        {top}
        {/* No register feed in this store: say so, it is not a fault. */}
        {off ? (
          <Card>
            <EmptyState title={t("coa.off.title")} body={t("coa.off.body")} />
          </Card>
        ) : (
          <ErrorState
            message={apiErrorMessage(error, t("coa.loadFailed"))}
            onRetry={() => { void refetch(); }}
            busy={isFetching}
          />
        )}
      </PageShell>
    );
  }

  const needle = search.trim().toLowerCase();
  const waiting = new Set(waitingDepartments(data));
  // The ones that wait for an answer first.
  const rows = [
    ...departments.filter((d) => waiting.has(d)),
    ...departments.filter((d) => !waiting.has(d)),
  ].filter((d) => {
    // A row must not leave the moment it is answered: by what is saved.
    if (show === "waiting" && !waiting.has(d)) return false;
    if (show === "none" && (isLine(d.line) || d.waiting)) return false;
    if (!needle) return true;
    return (
      d.name.toLowerCase().includes(needle)
      || d.pos_codes.some((code) => code.toLowerCase().includes(needle))
    );
  });
  const waitingCount = waiting.size;
  const lastClose = data.last_close;
  const problem = lastClose && !lastClose.ready
    ? PROBLEM[lastClose.problem] : undefined;
  // The first step says it already, with the button for it.
  const stepSaysIt = lastClose?.problem === "departments"
    && (missingNumbers.data?.numbers.length ?? 0) > 0;

  return (
    <PageShell>
      {top}

      {tab === "payments" ? (
        <StoreBookPaymentTypes
          data={data} onChange={replaceData}
          draft={payDraft} setDraft={setPayDraft} guard={payGuard}
          add={addPayment} adding={adding.open} onAdded={adding.close}
        />
      ) : (
      <>
      <StoreBookSetupSteps
        data={data}
        onShowWaiting={() => { setSearch(""); setShow("waiting"); }}
        onOpenPayments={() => openTab("payments")}
      />

      {!lastClose && <Alert tone="info">{t("coa.noCloseHint")}</Alert>}
      {problem && !stepSaysIt && (
        <Alert tone="warning">{t(problem)}</Alert>
      )}

      {departments.length === 0 ? (
        <Card>
          <EmptyState
            title={t("coa.empty.title")}
            body={t("coa.empty.body")}
            cta={(
              <ButtonLink to="/account/departments" tone="secondary">
                {t("coa.empty.cta")}
              </ButtonLink>
            )}
          />
        </Card>
      ) : (
        <form onSubmit={onSubmit} className={styles.form}>
          <Card padding="0">
            <div className={`ds-filter-bar ${styles.filters}`}>
              <Field label={t("posTx.search")}>
                <Input
                  type="search" value={search}
                  placeholder={t("dept.searchPlaceholder")}
                  onChange={(e) => setSearch(e.target.value)}
                  // Enter looks, it does not save the page.
                  onKeyDown={(e) => { if (e.key === "Enter") e.preventDefault(); }}
                />
              </Field>
              <Field label={t("coa.show")}>
                <Select value={show} onChange={(e) => setShow(e.target.value as Show)}>
                  <option value="all">{t("pb.all")}</option>
                  <option value="waiting">
                    {t("coa.show.waiting", { count: fmtNumber(waitingCount) })}
                  </option>
                  <option value="none">{t("coa.show.none")}</option>
                </Select>
              </Field>
            </div>
            <div className={styles.head} aria-hidden="true">
              <span>{t("coa.col.department")}</span>
              <span className={styles.right}>
                {lastClose
                  ? t("coa.col.soldOn", { day: formatDayLabel(lastClose.date) })
                  : t("coa.col.lastClose")}
              </span>
              <span>{t("coa.col.goesTo")}</span>
              <span className={styles.right}>{t("coa.col.onLine")}</span>
            </div>
            {rows.length === 0 ? (
              <p className={styles.noMatch}>{t("coa.noMatch")}</p>
            ) : (
              <ul className={styles.rows}>
                {rows.map((d) => (
                  <DepartmentRow
                    key={d.department_id}
                    department={d}
                    choice={choiceOf(d)}
                    isSaved={isSaved(d)}
                    groups={groups}
                    lineNames={lineNames}
                    disabled={busy}
                    usual={(line) => usualEffect(data, line)}
                    side={(line) => sideOf(data, line)}
                    saved={saved(d)}
                    onChoose={(next) => choose(d, next)}
                  />
                ))}
              </ul>
            )}
          </Card>

          {saveError && <Alert tone="error">{saveError}</Alert>}
          <FormActions guard={guard} note={t("coa.applies")}>
            <Button
              tone="secondary" disabled={!dirty || busy}
              onClick={() => { setDraft({}); setSaveError(null); }}
            >
              {t("permEditor.discard")}
            </Button>
            <Button type="submit" busy={busy} disabled={!dirty || busy}>
              {t("common.saveChanges")}
            </Button>
          </FormActions>
        </form>
      )}

      {data.fixed.length > 0 && (
        <Disclosure summary={t("coa.fixed.title")} prominent>
          <Card padding="0">
            <p className={styles.fixedHint}>{t("coa.fixed.hint")}</p>
            <ul className={styles.fixedRows}>
              {data.fixed.map((f) => {
                const cents = lastClose?.ready
                  ? lastClose.values[f.line] : undefined;
                return (
                  <li key={f.line} className={styles.fixedRow}>
                    <span className={styles.fixedLine}>
                      {lineNames.get(f.line) ?? f.line}
                    </span>
                    <span className={styles.fixedSource}>
                      {f.source === "payment_types" && !f.detail
                        ? t("coa.fixed.payment_types_none")
                        : t(FIXED_SOURCE[f.source], { numbers: f.detail })}
                    </span>
                    <span className={`${styles.num} ${styles.right}`}>
                      {cents == null ? "—" : fmtMoney2(cents / 100)}
                    </span>
                  </li>
                );
              })}
            </ul>
          </Card>
        </Disclosure>
      )}
      </>
      )}
    </PageShell>
  );
}

function DepartmentRow({
  department: d, choice, isSaved, groups, lineNames, disabled,
  usual, side, saved, onChoose,
}: {
  department: StoreBookAccountDepartment;
  choice: Choice;
  isSaved: boolean;
  groups: LineGroup[];
  lineNames: Map<string, string>;
  disabled: boolean;
  /** The sign a line starts with: minus in Out, plus elsewhere. */
  usual: (line: string) => 1 | -1;
  /** In, Out or NONE: what a place reads as. */
  side: (line: string) => string;
  /** What is stored now. */
  saved: Choice;
  onChoose: (next: Choice) => void;
}) {
  const t = useT();
  const onLine = isLine(choice.line);
  const sold = d.last_amount_cents;
  const types = useDepartmentTypes().data;
  const typeText = groupOfType(d.department_type, types);
  const ownSide = choice.line === IN || choice.line === OUT;
  // The line its money is on, by name: the choice itself says only
  // In or Out. A new one gets the department's name.
  const line = groups.flatMap((g) => g.lines).find((l) => l.key === choice.line);
  const lineName = !onLine ? null : ownSide ? d.name
    : line?.hidden ? t("coa.lineOff", { name: line.label })
      : line?.label ?? choice.line;

  // Lottery or money order money left on Taxable / Non tax counts as
  // sales: it reads as not answered, so In gives it a line of its own.
  const mode = types?.types.find((x) => x.key === d.department_type)?.revenue_mode;
  const passesOn = mode === "commission_only" || mode === "pass_through";
  const sideNow = (at: string) =>
    (passesOn && (at === "taxable_sales" || at === "non_taxable_sales") ? "" : side(at));

  function pick(next: string) {
    if (!d.waiting && next === sideNow(saved.line)) {
      onChoose(saved);      // back where it is
    } else if (next === NONE) {
      // Goods stay counted in Taxable / Non tax.
      const goods = d.default_line === MERCHANDISE || saved.line === MERCHANDISE;
      onChoose({
        line: goods ? MERCHANDISE : NONE, effect: 1,
        discount: goods ? choice.discount : null,
        refund: goods ? choice.refund : null,
      });
    } else {
      // Gas goes back to the sheet's own Fuel sales, never to a second line.
      const builtIn = !d.default_line.startsWith("line:")
        && side(d.default_line) === next;
      onChoose({
        ...choice,
        line: builtIn ? d.default_line : next,
        effect: builtIn ? d.default_effect : usual(next),
      });
    }
  }
  const picked = d.waiting && isSaved ? "" : sideNow(choice.line);
  const options = [
    { value: IN, label: t("coa.way.in") },
    { value: OUT, label: t("coa.way.out") },
    { value: NONE, label: t("coa.way.none") },
  ];

  // What its sales line keeps: the net sale less what goes apart.
  const salesPart = sold == null ? null : sold
    - (choice.discount ? d.last_discount_cents ?? 0 : 0)
    - (choice.refund ? d.last_refund_cents ?? 0 : 0);

  let result: string;
  if (choice.line === MERCHANDISE) result = t("coa.result.merchandise");
  else if (d.waiting && isSaved) result = t("coa.result.waiting");
  else if (choice.line === NONE) result = t("coa.result.none");
  else if (salesPart == null) result = "—";
  else result = signedMoney(choice.effect * salesPart);

  return (
    <li className={styles.row} data-unsaved={!isSaved || undefined}>
      <div className={styles.dept}>
        <span className={styles.name}>{d.name}</span>
        <span className={styles.meta}>
          {[
            d.pos_codes.length > 0
              ? t("coa.number", { numbers: d.pos_codes.join(", ") }) : t("coa.noNumber"),
            typeText,
          ].filter(Boolean).join(" · ")}
        </span>
        <span className={styles.tags}>
          {!d.is_active && <Pill tone="neutral">{t("coa.inactive")}</Pill>}
          {/* Swapped, never taken off: the rows below must not move
              under the next click. */}
          {d.waiting && (
            <Pill tone={isSaved ? "warning" : "accent"}>
              {t(isSaved ? "coa.waiting" : "coa.answered")}
            </Pill>
          )}
        </span>
      </div>

      <div className={styles.sold}>
        <span className={styles.cellLabel}>{t("coa.col.lastClose")}</span>
        <span className={styles.num}>
          {sold == null ? "—" : fmtMoney2(sold / 100)}
        </span>
      </div>

      <div className={styles.goesTo}>
        {d.waiting ? (
          <SegmentedControl<string>
            fullWidth disabled={disabled}
            aria-label={t("coa.wayOf", { name: d.name })}
            value={picked} onChange={pick} options={options}
          />
        ) : (
          <Select
            value={picked} disabled={disabled}
            aria-label={t("coa.wayOf", { name: d.name })}
            onChange={(e) => pick(e.target.value)}
          >
            {options.map((o) => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </Select>
        )}
      </div>

      <div className={styles.result}>
        <span className={styles.cellLabel}>{t("coa.col.onLine")}</span>
        <span className={onLine && sold != null ? styles.num : styles.resultText}>
          {result}
        </span>
        {lineName && <span className={styles.resultText}>{lineName}</span>}
      </div>

      {/* Seldom needed, so folded away: lines apart for its discounts
          and refunds. Open while one of them is set. In adds and Out
          subtracts by itself: nobody is asked for a sign.
          A department on no line puts nothing on the sheet, and one
          still asked says where first: no fold. */}
      {choice.line !== NONE && !d.waiting && (
        <div className={styles.more}>
          <Disclosure
            summary={t("coa.more")}
            defaultOpen={choice.discount != null || choice.refund != null}
          >
            <div className={styles.apart}>
              <ApartSelect
                label={t("coa.apart.discounts")}
                ariaLabel={t("coa.apart.discountsOf", { name: d.name })}
                value={choice.discount}
                cents={d.last_discount_cents}
                groups={groups} lineNames={lineNames} disabled={disabled}
                onChange={(discount) => onChoose({ ...choice, discount })}
              />
              <ApartSelect
                label={t("coa.apart.refunds")}
                ariaLabel={t("coa.apart.refundsOf", { name: d.name })}
                value={choice.refund}
                cents={d.last_refund_cents}
                groups={groups} lineNames={lineNames} disabled={disabled}
                onChange={(refund) => onChoose({ ...choice, refund })}
              />
            </div>
          </Disclosure>
        </div>
      )}
    </li>
  );
}

/** Where a department's discounts (or its refunds) go: "Leave in
 *  sales", or one of the lines a department may be put on. */
function ApartSelect({
  label, ariaLabel, value, cents, groups, lineNames, disabled, onChange,
}: {
  label: string;
  ariaLabel: string;
  value: string | null;
  cents: number | null;
  groups: LineGroup[];
  lineNames: Map<string, string>;
  disabled: boolean;
  onChange: (next: string | null) => void;
}) {
  const t = useT();
  // A line the sheet dropped since this was saved still shows.
  const known = value == null || lineNames.has(value);
  return (
    <Field
      label={label}
      hint={cents ? t("coa.apart.last", { amount: fmtMoney2(cents / 100) }) : undefined}
    >
      <Select
        value={value ?? ""} disabled={disabled} aria-label={ariaLabel}
        onChange={(e) => onChange(e.target.value || null)}
      >
        <option value="">{t("coa.apart.inSales")}</option>
        {groups.map((group) => (
          <optgroup key={group.label} label={group.label}>
            {group.lines
              // A hidden line is offered only while it is the choice.
              .filter((line) => !line.hidden || line.key === value)
              .map((line) => (
                <option key={line.key} value={line.key}>
                  {line.hidden
                    ? t("coa.lineOff", { name: line.label })
                    : line.label}
                </option>
              ))}
          </optgroup>
        ))}
        {!known && value && <option value={value}>{value}</option>}
      </Select>
    </Field>
  );
}
