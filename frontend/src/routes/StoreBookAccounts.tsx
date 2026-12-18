import { useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  saveStoreBookAccounts, storeBookLabel, useStoreBookAccounts,
  type StoreBookAccountDepartment, type StoreBookAccounts,
} from "../api/storebook";
import { ApiError, apiErrorMessage } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { typeName } from "../lib/departmentTypes";
import { useDepartmentTypes } from "../api/dayclose";
import { formatDayLabel } from "../lib/datetime";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import {
  Alert, Button, ButtonLink, Card, EmptyState, ErrorState, Field,
  FormActions, InfoTip, Input, PageHeader, PageShell, PageSkeleton,
  Pill, Section, SegmentedControl, Select, TabsBar, TabsButton,
  useToast,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import StoreBookLinesSetup from "../components/StoreBookLinesSetup";
import StoreBookPaymentTypes, {
  type PaymentTypeDrafts,
} from "../components/StoreBookPaymentTypes";
import { useT, type MessageKey } from "../i18n";
import { navWord } from "../i18n/navWords";
import styles from "./StoreBookAccounts.module.css";

// /app/store-book/accounts — the chart of accounts.
//
// Which daily book line each register department's sales go to, and
// whether they are added to it or subtracted from it. One rule, shown
// on every row: a line is the sum of what is put on it. The server
// owns the arithmetic (`api/Modules/StoreBook/Services/accounts.py`);
// this page only turns one department's latest figure around its
// plus or minus so the person sees what their choice does.
//
// A department goes to a daily book line, to MERCHANDISE (its sales
// stay in the register's tax report split, Taxable / Non tax) or to
// NONE (on no line). Its discounts and its refunds may go to lines of
// their own ("Discounts go to" / "Refunds go to", default "Leave in
// sales"; owner 2026-12-16): its sales line then holds the net sale
// less what was taken apart, so its lines still add up to the net.
//
// Three tabs (`?tab=lines` / `?tab=payments` deep-link the others):
// Departments (where each one goes), Lines (the store's own lines: add,
// hide, rename, delete — components/StoreBookLinesSetup.tsx) and
// Payment types (what each register payment number is —
// components/StoreBookPaymentTypes.tsx).

const MERCHANDISE = "merchandise";
const NONE = "none";

type Choice = {
  line: string;
  effect: 1 | -1;
  // Where its discounts / refunds go; null = left in its sales.
  discount: string | null;
  refund: string | null;
};
type Show = "all" | "changed" | "none";

const FIXED_SOURCE: Record<string, MessageKey> = {
  tax_report_taxed: "coa.fixed.tax_report_taxed",
  tax_report_untaxed: "coa.fixed.tax_report_untaxed",
  tax_collected: "coa.fixed.tax_collected",
  payment_types: "coa.fixed.payment_types",
  pay_at_pump: "coa.fixed.pay_at_pump",
  payouts: "coa.fixed.payouts",
  day_close: "coa.fixed.day_close",
};

const PROBLEM: Record<string, MessageKey> = {
  tax_split: "coa.problem.tax_split",
  departments: "coa.problem.departments",
  waiting: "coa.problem.waiting",
};

function isLine(line: string): boolean {
  return line !== MERCHANDISE && line !== NONE;
}

function sameChoice(a: Choice, b: Choice): boolean {
  // The effect only means something on a real line.
  return a.line === b.line && (!isLine(a.line) || a.effect === b.effect)
    && a.discount === b.discount && a.refund === b.refund;
}

/** A cents amount with its sign always written: +$497.00, -$120.00. */
function signedMoney(cents: number): string {
  return (cents > 0 ? "+" : "") + fmtMoney2(cents / 100);
}

type LineGroup = {
  label: string;
  lines: { key: string; label: string; hidden: boolean }[];
};

// The section the store's own lines sit in (Services/lines.py).
const OWN_SECTION = "store_lines";

/** Every line of the sheet by key, named the way a person reads it:
 *  a built-in line whose own name says little ("Amount", "Purchases")
 *  carries its section's name; the store's own line is its name. */
function lineNaming(data: StoreBookAccounts): Map<string, string> {
  const names = new Map<string, string>();
  for (const column of data.layout) {
    for (const section of column.sections) {
      const sectionName = storeBookLabel(section.key, section.label);
      for (const field of section.fields) {
        const name = storeBookLabel(field.key, field.label);
        let label = name;
        if (section.key === OWN_SECTION) {
          label = name;
        } else if (section.fields.length === 1) {
          if (sectionName.length > name.length) label = sectionName;
        } else if (!name.toLowerCase().startsWith(sectionName.toLowerCase())) {
          label = `${sectionName} · ${name}`;
        }
        names.set(field.key, label);
      }
    }
  }
  return names;
}

/** The lines a department may be put on, grouped by column. A hidden
 *  line is marked: a row offers it only while it is that row's choice. */
function lineGroups(
  data: StoreBookAccounts, names: Map<string, string>,
): LineGroup[] {
  const targets = new Set(data.targets);
  const hidden = new Set(data.lines.filter((l) => l.hidden).map((l) => l.key));
  const groups: LineGroup[] = [];
  for (const column of data.layout) {
    const lines: LineGroup["lines"] = [];
    for (const section of column.sections) {
      for (const field of section.fields) {
        if (!targets.has(field.key)) continue;
        lines.push({
          key: field.key,
          label: names.get(field.key) ?? field.label,
          hidden: hidden.has(field.key),
        });
      }
    }
    if (lines.length > 0) {
      groups.push({
        label: storeBookLabel(column.column, column.label, "column"),
        lines,
      });
    }
  }
  return groups;
}

type Tab = "departments" | "lines" | "payments";

export default function StoreBookAccounts() {
  const t = useT();
  const toast = useToast();
  const queryClient = useQueryClient();
  const { data, isLoading, isError, error, refetch, isFetching } =
    useStoreBookAccounts();

  // Only what the person changed and has not saved, by department.
  const [draft, setDraft] = useState<Record<number, Choice>>({});
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [show, setShow] = useState<Show>("all");
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab");
  const tab: Tab = asked === "lines" || asked === "payments" ? asked : "departments";
  function openTab(next: Tab) {
    setParams((prev) => {
      const out = new URLSearchParams(prev);
      if (next === "departments") out.delete("tab");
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
  const defaultOf = (d: StoreBookAccountDepartment): Choice => ({
    line: d.default_line, effect: d.default_effect,
    discount: null, refund: null,
  });

  const pending = departments.filter((d) => !sameChoice(choiceOf(d), saved(d)));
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
            department_id: d.department_id, line: choice.line,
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

  const title = (
    <>
      {navWord("Chart of accounts")}
      <InfoTip text={t("coa.tip")} />
    </>
  );

  if (isLoading) {
    return (
      <PageShell>
        <PageCrumbs />
        <PageHeader title={title} />
        <PageSkeleton header={false} />
      </PageShell>
    );
  }
  if (isError || !data) {
    // 404 = this store has no register feed: say so, it is not a fault.
    const off = error instanceof ApiError && error.status === 404;
    return (
      <PageShell>
        <PageCrumbs />
        <PageHeader title={title} />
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
  const rows = departments.filter((d) => {
    const choice = choiceOf(d);
    if (show === "changed" && sameChoice(choice, defaultOf(d))) return false;
    if (show === "none" && choice.line !== NONE) return false;
    if (!needle) return true;
    return (
      d.name.toLowerCase().includes(needle)
      || d.pos_codes.some((code) => code.toLowerCase().includes(needle))
    );
  });
  const changedCount = departments.filter(
    (d) => !sameChoice(choiceOf(d), defaultOf(d)),
  ).length;
  const noLineCount = departments.filter(
    (d) => choiceOf(d).line === NONE,
  ).length;
  const lastClose = data.last_close;
  const problem = lastClose && !lastClose.ready
    ? PROBLEM[lastClose.problem] : undefined;

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader title={title} subtitle={t("coa.subtitle")} />

      <TabsBar>
        <TabsButton active={tab === "departments"} onClick={() => openTab("departments")}>
          {t("coa.tab.departments")}
        </TabsButton>
        <TabsButton active={tab === "lines"} onClick={() => openTab("lines")}>
          {t("coa.tab.lines")}
        </TabsButton>
        <TabsButton active={tab === "payments"} onClick={() => openTab("payments")}>
          {t("coa.tab.payments")}
        </TabsButton>
      </TabsBar>

      {tab === "payments" ? (
        <StoreBookPaymentTypes
          data={data} onChange={replaceData}
          draft={payDraft} setDraft={setPayDraft} guard={payGuard}
        />
      ) : tab === "lines" ? (
        <StoreBookLinesSetup
          data={data} names={lineNames} onChange={replaceData}
        />
      ) : (
      <>
      <Card padding="0">
        <dl className={styles.stats}>
          <div className={styles.stat}>
            <dt>{t("coa.lastClose")}</dt>
            <dd>
              {lastClose ? formatDayLabel(lastClose.date) : t("coa.noClose")}
            </dd>
          </div>
          <div className={styles.stat}>
            <dt>{t("coa.stat.departments")}</dt>
            <dd className={styles.num}>{fmtNumber(departments.length)}</dd>
          </div>
          <div className={styles.stat}>
            <dt>{t("coa.stat.changed")}</dt>
            <dd className={styles.num}>{fmtNumber(changedCount)}</dd>
          </div>
          <div className={styles.stat}>
            <dt>{t("coa.stat.noLine")}</dt>
            <dd className={styles.num}>{fmtNumber(noLineCount)}</dd>
          </div>
        </dl>
      </Card>

      {!lastClose && <Alert tone="info">{t("coa.noCloseHint")}</Alert>}
      {problem && <Alert tone="warning">{t(problem)}</Alert>}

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
          <Section title={t("coa.departments")}>
            <div className={styles.controls}>
              <Input
                type="search" value={search}
                className={styles.search}
                placeholder={t("coa.search")}
                aria-label={t("coa.search")}
                onChange={(e) => setSearch(e.target.value)}
              />
              <Select
                className={styles.show}
                value={show} aria-label={t("coa.show")}
                onChange={(e) => setShow(e.target.value as Show)}
              >
                <option value="all">{t("coa.show.all")}</option>
                <option value="changed">{t("coa.show.changed")}</option>
                <option value="none">{t("coa.show.none")}</option>
              </Select>
            </div>

            <Card padding="0">
              <div className={styles.head} aria-hidden="true">
                <span>{t("coa.col.department")}</span>
                <span className={styles.right}>{t("coa.col.lastClose")}</span>
                <span>{t("coa.col.goesTo")}</span>
                <span>{t("coa.col.effect")}</span>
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
                      isSaved={sameChoice(choiceOf(d), saved(d))}
                      isDefault={sameChoice(choiceOf(d), defaultOf(d))}
                      groups={groups}
                      lineNames={lineNames}
                      disabled={busy}
                      onChoose={(next) => choose(d, next)}
                      onReset={() => choose(d, defaultOf(d))}
                    />
                  ))}
                </ul>
              )}
            </Card>
          </Section>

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
        <Section title={t("coa.fixed.title")}>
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
                      {t(FIXED_SOURCE[f.source], { numbers: f.detail })}
                    </span>
                    <span className={`${styles.num} ${styles.right}`}>
                      {cents == null ? "—" : fmtMoney2(cents / 100)}
                    </span>
                  </li>
                );
              })}
            </ul>
          </Card>
        </Section>
      )}
      </>
      )}
    </PageShell>
  );
}

function DepartmentRow({
  department: d, choice, isSaved, isDefault, groups, lineNames, disabled,
  onChoose, onReset,
}: {
  department: StoreBookAccountDepartment;
  choice: Choice;
  isSaved: boolean;
  isDefault: boolean;
  groups: LineGroup[];
  lineNames: Map<string, string>;
  disabled: boolean;
  onChoose: (next: Choice) => void;
  onReset: () => void;
}) {
  const t = useT();
  const onLine = isLine(choice.line);
  const sold = d.last_amount_cents;
  const types = useDepartmentTypes().data?.types;
  const typeText = d.department_type ? typeName(d.department_type, types) : "";
  // A line the sheet dropped since this was saved still shows, so the
  // person sees what is stored instead of a silently different value.
  const knownLine = !onLine || lineNames.has(choice.line);

  // What its sales line keeps: the net sale less what goes apart.
  const salesPart = sold == null ? null : sold
    - (choice.discount ? d.last_discount_cents ?? 0 : 0)
    - (choice.refund ? d.last_refund_cents ?? 0 : 0);

  let result: string;
  if (choice.line === MERCHANDISE) result = t("coa.result.merchandise");
  else if (choice.line === NONE) result = t("coa.result.none");
  else if (salesPart == null) result = "—";
  else result = signedMoney(choice.effect * salesPart);

  return (
    <li className={styles.row} data-unsaved={!isSaved || undefined}>
      <div className={styles.dept}>
        <span className={styles.name}>{d.name}</span>
        <span className={styles.meta}>
          {t("coa.number", { numbers: d.pos_codes.join(", ") })}
          {typeText ? ` · ${typeText}` : ""}
        </span>
        <span className={styles.tags}>
          {!d.is_active && <Pill tone="neutral">{t("coa.inactive")}</Pill>}
          {!isDefault && <Pill tone="info">{t("coa.changed")}</Pill>}
          {!isDefault && (
            <button
              type="button" className={styles.reset} disabled={disabled}
              aria-label={t("coa.resetOf", { name: d.name })}
              onClick={onReset}
            >
              {t("coa.reset")}
            </button>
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
        <Select
          value={choice.line} disabled={disabled}
          aria-label={t("coa.goesToOf", { name: d.name })}
          onChange={(e) => onChoose({
            ...choice,
            line: e.target.value,
            // A fresh line starts on what the type says when that is
            // its line, else on plain "add".
            effect: e.target.value === d.default_line ? d.default_effect : 1,
          })}
        >
          {groups.map((group) => (
            <optgroup key={group.label} label={group.label}>
              {group.lines
                // A hidden line is offered only while it is the choice.
                .filter((line) => !line.hidden || line.key === choice.line)
                .map((line) => (
                  <option key={line.key} value={line.key}>
                    {line.hidden ? t("coa.lines.hiddenOption", { name: line.label }) : line.label}
                  </option>
                ))}
            </optgroup>
          ))}
          <optgroup label={t("coa.group.other")}>
            <option value={MERCHANDISE}>{t("coa.opt.merchandise")}</option>
            <option value={NONE}>{t("coa.opt.none")}</option>
            {!knownLine && <option value={choice.line}>{choice.line}</option>}
          </optgroup>
        </Select>
      </div>

      <div className={styles.effect}>
        {onLine ? (
          <SegmentedControl<1 | -1>
            fullWidth disabled={disabled}
            aria-label={t("coa.effectOf", { name: d.name })}
            value={choice.effect}
            onChange={(effect) => onChoose({ ...choice, effect })}
            options={[
              {
                value: 1,
                label: <><span aria-hidden="true">+</span> {t("coa.add")}</>,
              },
              {
                value: -1,
                label: <><span aria-hidden="true">−</span> {t("coa.subtract")}</>,
              },
            ]}
          />
        ) : (
          <span className={styles.noEffect} aria-hidden="true">—</span>
        )}
      </div>

      <div className={styles.result}>
        <span className={styles.cellLabel}>{t("coa.col.onLine")}</span>
        <span className={onLine && sold != null ? styles.num : styles.resultText}>
          {result}
        </span>
      </div>

      {/* A department on no line puts nothing on the sheet, its
          discounts and refunds included: the two choices disappear. */}
      {choice.line !== NONE && (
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
                    ? t("coa.lines.hiddenOption", { name: line.label })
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
