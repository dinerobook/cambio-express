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
import { useDepartmentTypes, useMissingDepartmentNumbers } from "../api/dayclose";
import { formatDayLabel } from "../lib/datetime";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import {
  IN, MERCHANDISE, NONE, OUT, isLine, lineGroups, lineNaming, usualEffect,
  waitingDepartments,
  type LineGroup,
} from "../lib/storeBookLines";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import {
  Alert, Button, ButtonLink, Card, Disclosure, EmptyState, ErrorState, Field,
  FormActions, InfoTip, Input, PageHeader, PageShell, PageSkeleton,
  Pill, Section, SegmentedControl, Select, TabsBar, TabsButton,
  useToast,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import StarterLinesModal from "../components/StarterLinesModal";
import StoreBookSetupSteps from "../components/StoreBookSetupSteps";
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
// NONE (on no line). What the register has no place for WAITS until a
// person says In, Out or Don't show (owner, 2026-12-23): those rows
// come first with three buttons, and In / Out makes a line of the
// department's own name on save. Its discounts and its refunds may go to lines of
// their own ("Discounts go to" / "Refunds go to", default "Leave in
// sales"; owner 2026-12-16): its sales line then holds the net sale
// less what was taken apart, so its lines still add up to the net.
//
// Three tabs (`?tab=lines` / `?tab=payments` deep-link the others):
// Departments (where each one goes), Lines (the store's own lines: add,
// hide, rename, delete — components/StoreBookLinesSetup.tsx) and
// Payment types (what each register payment number is —
// components/StoreBookPaymentTypes.tsx).

type Choice = {
  line: string;
  effect: 1 | -1;
  // Where its discounts / refunds go; null = left in its sales.
  discount: string | null;
  refund: string | null;
  /** Back to what its type says, "No line" of its own included. */
  reset?: true;
};
type Show = "all" | "waiting" | "changed" | "none";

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

function sameChoice(a: Choice, b: Choice): boolean {
  // The effect only means something on a real line.
  return a.line === b.line && (!isLine(a.line) || a.effect === b.effect)
    && a.discount === b.discount && a.refund === b.refund;
}

/** A cents amount with its sign always written: +$497.00, -$120.00. */
function signedMoney(cents: number): string {
  return (cents > 0 ? "+" : "") + fmtMoney2(cents / 100);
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
  const [readyMade, setReadyMade] = useState(false);
  const missingNumbers = useMissingDepartmentNumbers(canDo("departments.create"));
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
    discount: null, refund: null, reset: true,
  });
  const isSaved = (d: StoreBookAccountDepartment) => {
    const choice = choiceOf(d);
    // "Don't show" is an answer, though it is on no line already.
    if (d.waiting) return draft[d.department_id] == null;
    return sameChoice(choice, saved(d)) && (!choice.reset || d.is_default);
  };
  const followsType = (d: StoreBookAccountDepartment) => {
    if (d.waiting) return true;
    const choice = choiceOf(d);
    return sameChoice(choice, defaultOf(d))
      && (choice.line !== NONE || Boolean(choice.reset) || d.is_default);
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
            line: choice.reset ? null : choice.line,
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
  const waiting = new Set(waitingDepartments(data));
  // The ones that wait for an answer first.
  const rows = [
    ...departments.filter((d) => waiting.has(d)),
    ...departments.filter((d) => !waiting.has(d)),
  ].filter((d) => {
    // A row must not leave the moment it is answered: by what is saved,
    // or still being changed.
    if (show === "changed" && followsType(d) && isSaved(d)) return false;
    if (show === "waiting" && !waiting.has(d)) return false;
    if (show === "none" && (d.line !== NONE || d.waiting)) return false;
    if (!needle) return true;
    return (
      d.name.toLowerCase().includes(needle)
      || d.pos_codes.some((code) => code.toLowerCase().includes(needle))
    );
  });
  const waitingCount = waiting.size;
  const changedCount = departments.filter(
    (d) => !followsType(d),
  ).length;
  const lastClose = data.last_close;
  const problem = lastClose && !lastClose.ready
    ? PROBLEM[lastClose.problem] : undefined;
  // The first step says it already, with the button for it.
  const stepSaysIt = lastClose?.problem === "departments"
    && (missingNumbers.data?.numbers.length ?? 0) > 0;

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader title={title} />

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
      <StoreBookSetupSteps
        data={data}
        onShowWaiting={() => { setSearch(""); setShow("waiting"); }}
        onAddLines={() => setReadyMade(true)}
        onOpenPayments={() => openTab("payments")}
      />
      <StarterLinesModal
        open={readyMade} data={data}
        onClose={() => setReadyMade(false)} onAdded={replaceData}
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
          <Section title={t("coa.departments")}>
            <div className={styles.controls}>
              <Input
                type="search" value={search}
                className={styles.search}
                placeholder={t("coa.search")}
                aria-label={t("coa.search")}
                onChange={(e) => setSearch(e.target.value)}
                // Enter looks, it does not save the page.
                onKeyDown={(e) => { if (e.key === "Enter") e.preventDefault(); }}
              />
              <Select
                className={styles.show}
                value={show} aria-label={t("coa.show")}
                onChange={(e) => setShow(e.target.value as Show)}
              >
                <option value="all">{t("coa.show.all")}</option>
                <option value="waiting">
                  {t("coa.show.waiting", { count: fmtNumber(waitingCount) })}
                </option>
                <option value="changed">
                  {t("coa.show.changed", { count: fmtNumber(changedCount) })}
                </option>
                <option value="none">{t("coa.show.none")}</option>
              </Select>
            </div>

            <Card padding="0">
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
                      isDefault={followsType(d)}
                      groups={groups}
                      lineNames={lineNames}
                      disabled={busy}
                      usual={(line) => usualEffect(data, line)}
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
        </Disclosure>
      )}
      </>
      )}
    </PageShell>
  );
}

function DepartmentRow({
  department: d, choice, isSaved, isDefault, groups, lineNames, disabled,
  usual, onChoose, onReset,
}: {
  department: StoreBookAccountDepartment;
  choice: Choice;
  isSaved: boolean;
  isDefault: boolean;
  groups: LineGroup[];
  lineNames: Map<string, string>;
  disabled: boolean;
  /** The sign a line starts with: minus in Out, plus elsewhere. */
  usual: (line: string) => 1 | -1;
  onChoose: (next: Choice) => void;
  onReset: () => void;
}) {
  const t = useT();
  const onLine = isLine(choice.line);
  const sold = d.last_amount_cents;
  const typeText = groupOfType(d.department_type, useDepartmentTypes().data);
  // A line the sheet dropped since this was saved still shows, so the
  // person sees what is stored instead of a silently different value.
  const ownSide = choice.line === IN || choice.line === OUT;
  const knownLine = !onLine || ownSide || lineNames.has(choice.line);

  // "In" or "Out" beside the figure: money paid out arrives as a minus
  // and is a plus figure on an Out line.
  const columnLabel = choice.line === IN ? t("coa.way.in")
    : choice.line === OUT ? t("coa.way.out")
      : groups.find(
        (g) => g.lines.some((line) => line.key === choice.line),
      )?.label;
  const pick = (line: string) => onChoose({
    ...choice, reset: undefined, line,
    // A fresh line starts on what the type says when that is its
    // line, else on the line's column's usual sign.
    effect: line === d.default_line ? d.default_effect : usual(line),
  });
  // One that waits is asked with three buttons; a line it shares with
  // others is picked in its More settings.
  const lineSelect = (
    <Select
      value={d.waiting && isSaved ? "" : choice.line} disabled={disabled}
      aria-label={t("coa.goesToOf", { name: d.name })}
      onChange={(e) => pick(e.target.value)}
    >
      {d.waiting && isSaved && <option value="" disabled>{t("coa.form.pick")}</option>}
      <optgroup label={t("coa.group.own")}>
        <option value={IN}>{t("coa.opt.in", { name: d.name })}</option>
        <option value={OUT}>{t("coa.opt.out", { name: d.name })}</option>
      </optgroup>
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
  );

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
          {!isDefault && !d.waiting && <Pill tone="info">{t("coa.changed")}</Pill>}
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
        {d.waiting ? (
          <SegmentedControl<string>
            fullWidth disabled={disabled}
            aria-label={t("coa.wayOf", { name: d.name })}
            value={isSaved ? "" : choice.line}
            onChange={pick}
            options={[
              { value: IN, label: t("coa.way.in") },
              { value: OUT, label: t("coa.way.out") },
              { value: NONE, label: t("coa.way.none") },
            ]}
          />
        ) : lineSelect}
      </div>

      <div className={styles.result}>
        <span className={styles.cellLabel}>{t("coa.col.onLine")}</span>
        <span className={onLine && sold != null ? styles.num : styles.resultText}>
          {result}
        </span>
        {onLine && sold != null && columnLabel && (
          <span className={styles.resultText}>{columnLabel}</span>
        )}
      </div>

      {/* Seldom needed, so folded away: whether it adds or subtracts
          (set by the line's column on its own), and lines apart for its
          discounts and refunds. Open while one of them is not as usual.
          A department on no line puts nothing on the sheet: no fold,
          but for one still asked, which may share another's line. */}
      {(choice.line !== NONE || d.waiting) && (
        <div className={styles.more}>
          <Disclosure
            summary={t("coa.more")}
            defaultOpen={choice.discount != null || choice.refund != null
              || (onLine && choice.effect !== usual(choice.line)
                && choice.effect !== d.default_effect)}
          >
            <div className={styles.apart}>
              {d.waiting && <Field label={t("coa.shareLine")}>{lineSelect}</Field>}
              {onLine && !ownSide && (
                <div className={styles.effect}>
                  <span className={styles.effectLabel}>{t("coa.col.effect")}</span>
                  <SegmentedControl<1 | -1>
                    fullWidth disabled={disabled}
                    aria-label={t("coa.effectOf", { name: d.name })}
                    value={choice.effect}
                    onChange={(effect) => onChoose({ ...choice, reset: undefined, effect })}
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
                </div>
              )}
              {choice.line !== NONE && (<>
              <ApartSelect
                label={t("coa.apart.discounts")}
                ariaLabel={t("coa.apart.discountsOf", { name: d.name })}
                value={choice.discount}
                cents={d.last_discount_cents}
                groups={groups} lineNames={lineNames} disabled={disabled}
                onChange={(discount) => onChoose({ ...choice, reset: undefined, discount })}
              />
              <ApartSelect
                label={t("coa.apart.refunds")}
                ariaLabel={t("coa.apart.refundsOf", { name: d.name })}
                value={choice.refund}
                cents={d.last_refund_cents}
                groups={groups} lineNames={lineNames} disabled={disabled}
                onChange={(refund) => onChoose({ ...choice, reset: undefined, refund })}
              />
              </>)}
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
