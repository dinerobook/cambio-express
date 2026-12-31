import { useRef, useState, type ReactNode } from "react";
import * as Popover from "@radix-ui/react-popover";

import { isIsoDay, formatDate } from "../../lib/datetime";
import { rangeLabel } from "../../lib/dateRanges";
import { fmtNumber } from "../../lib/formatters";
import { t as translate, useT } from "../../i18n";
import { Button } from "./Button";
import { Checkbox } from "./Checkbox";
import { DateInput } from "./DateInput";
import { Field } from "./Field";
import { Input } from "./Input";
import { Select } from "./Select";
import styles from "./FilterBar.module.css";

// The search and filters of a list, in ONE row (UI-STANDARDS §7
// "Filter bar"): the search box, a "Filters" button that opens every
// filter of the list in a panel, and the list's own actions on the
// right. A filter that is on shows under the row as a chip that says
// what it is and takes it off, so nothing is hidden and an unfiltered
// list costs one line. <DataTable search filters> draws it as the top
// of the table; a page whose filters also narrow figures above the
// table (Transactions) renders it itself.

/** Where a list keeps its filters: `useUrlFilterState` (the URL, for
 *  every paged list) or `useLocalFilters` (a short list the browser
 *  holds whole). */
export interface FilterControls<K extends string = string> {
  params: Record<K, string>;
  /** What is being typed, before the debounce writes it. */
  draft: Partial<Record<K, string>>;
  setParams(patch: Partial<Record<K, string>>): void;
  debounced(key: K, value: string): void;
}

export interface FilterOption { value: string; label: string }
export interface FilterOptionGroup { group: string; options: FilterOption[] }

/** One filter of a list. Empty ("") is always "off". */
export type ListFilter<K extends string = string> =
  | {
    type?: "select"; key: K; label: string;
    options: readonly (FilterOption | FilterOptionGroup)[];
    /** The words of the "off" choice (default "Any"). */
    any?: string;
  }
  /** On or off: "1" or "". */
  | { type: "tick"; key: K; label: string }
  /** Between two days; either end may be open. */
  | { type: "dates"; from: K; to: K; label: string };

export interface FilterBarProps<K extends string = string> {
  controls?: FilterControls<K>;
  /** Shows the search box (the `q` filter), with this placeholder. */
  search?: string;
  /** Its accessible name, when "Search" says too little. */
  searchLabel?: string;
  filters?: readonly ListFilter<NoInfer<K>>[];
  /** Beside the filters: a period every list of this kind has (the
   *  kit <DateRangePicker>), a bulk action, a short status in
   *  `ds-muted`. */
  tools?: ReactNode;
  /** The list's own actions, on the right (Export CSV, a count). */
  actions?: ReactNode;
  className?: string;
}

const keysOf = (f: ListFilter): string[] => (f.type === "dates" ? [f.from, f.to] : [f.key]);

/** What a filter that is on says ("Status: Sent"), else null. */
function chipText(f: ListFilter, params: Record<string, string>): string | null {
  if (f.type === "dates") {
    const [from, to] = [params[f.from], params[f.to]].map((d) => (isIsoDay(d) ? d : ""));
    if (!from && !to) return null;
    const days = from && to ? rangeLabel({ from, to })
      : from ? translate("filter.since", { date: formatDate(from) })
        : translate("filter.until", { date: formatDate(to) });
    return `${f.label}: ${days}`;
  }
  const value = params[f.key];
  if (!value) return null;
  if (f.type === "tick") return f.label;
  const picked = f.options
    .flatMap((o) => ("group" in o ? o.options : [o]))
    .find((o) => o.value === value);
  // The options may still be loading (a store's departments).
  return picked ? `${f.label}: ${picked.label}` : f.label;
}

export function FilterBar<K extends string = string>({
  controls, search, searchLabel, filters: typedFilters = [], tools, actions, className,
}: FilterBarProps<K>) {
  const t = useT();
  // The keys are checked where a page writes them; inside, a filter
  // reads and writes them as plain strings.
  const state = controls as FilterControls | undefined;
  const filters = typedFilters as readonly ListFilter[];
  const on = state
    ? filters.flatMap((f) => {
      const text = chipText(f, state.params);
      return text ? [{ keys: keysOf(f), text }] : [];
    })
    : [];
  const clear = (keys: string[]) =>
    state?.setParams(Object.fromEntries(keys.map((k) => [k, ""])));
  const clearAll = () => clear(on.flatMap((c) => c.keys));

  return (
    <div className={[styles.root, className].filter(Boolean).join(" ")} data-filter-bar="">
      <div className={styles.row}>
        {state && search != null && (
          <div className={styles.search}>
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
              <circle cx="11" cy="11" r="7" />
              <line x1="16.5" y1="16.5" x2="21" y2="21" />
            </svg>
            <Input
              type="search"
              aria-label={searchLabel ?? t("filter.search")}
              placeholder={search}
              value={state.draft.q ?? state.params.q ?? ""}
              onChange={(e) => state.debounced("q", e.target.value)}
              // Enter looks; it does not send the form the list sits in.
              onKeyDown={(e) => { if (e.key === "Enter") e.preventDefault(); }}
            />
          </div>
        )}
        {state && filters.length > 0 && (
          <FilterPanel
            state={state} filters={filters} count={on.length} onClearAll={clearAll}
          />
        )}
        {tools}
        {actions && <div className={styles.actions}>{actions}</div>}
      </div>
      {on.length > 0 && (
        <ul className={styles.chips} aria-label={t("filter.on")}>
          {on.map((c) => (
            <li key={c.keys[0]}>
              <button
                type="button" className={styles.chip}
                aria-label={t("filter.remove", { filter: c.text })}
                onClick={() => clear(c.keys)}
              >
                <span>{c.text}</span>
                <svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true" focusable="false">
                  <line x1="6" y1="6" x2="18" y2="18" />
                  <line x1="18" y1="6" x2="6" y2="18" />
                </svg>
              </button>
            </li>
          ))}
          {on.length > 1 && (
            <li>
              <Button tone="ghost" size="sm" onClick={clearAll}>{t("filter.clearAll")}</Button>
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

function FilterPanel({ state, filters, count, onClearAll }: {
  state: FilterControls;
  filters: readonly ListFilter[];
  count: number;
  onClearAll: () => void;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>
        <Button
          tone="secondary" className={styles.trigger}
          aria-label={count > 0
            ? t("filter.buttonOn", { count: fmtNumber(count) }) : t("filter.button")}
        >
          <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
            <line x1="4" y1="7" x2="20" y2="7" />
            <line x1="7" y1="12" x2="17" y2="12" />
            <line x1="10" y1="17" x2="14" y2="17" />
          </svg>
          {t("filter.button")}
          {count > 0 && <span className={styles.count}>{fmtNumber(count)}</span>}
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          ref={panel}
          className={`${styles.panel} ds-popover`}
          side="bottom" align="start" sideOffset={6} collisionPadding={8}
          aria-label={t("filter.button")}
          // The panel itself takes the focus: landing on a date box
          // would open its calendar over the other filters.
          onOpenAutoFocus={(e) => { e.preventDefault(); panel.current?.focus(); }}
        >
          <div className={styles.head}>
            <strong>{t("filter.button")}</strong>
            {count > 0 && (
              <Button tone="ghost" size="sm" onClick={onClearAll}>{t("filter.clearAll")}</Button>
            )}
          </div>
          {filters.map((f) => (
            <FilterControl key={keysOf(f)[0]} filter={f} state={state} />
          ))}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

function FilterControl({ filter: f, state }: { filter: ListFilter; state: FilterControls }) {
  const t = useT();
  if (f.type === "tick") {
    return (
      <Checkbox
        checked={state.params[f.key] === "1"}
        onChange={(next) => state.setParams({ [f.key]: next ? "1" : "" })}
      >
        {f.label}
      </Checkbox>
    );
  }
  if (f.type === "dates") {
    return (
      <div role="group" aria-label={f.label} className={styles.dates}>
        <span className="ds-field__label">{f.label}</span>
        <DayFilter
          label={t("filter.from")} value={state.params[f.from]}
          onChange={(day) => state.setParams({ [f.from]: day })}
        />
        <DayFilter
          label={t("filter.to")} value={state.params[f.to]}
          onChange={(day) => state.setParams({ [f.to]: day })}
        />
      </div>
    );
  }
  const option = (o: FilterOption) => <option key={o.value} value={o.value}>{o.label}</option>;
  return (
    <Field label={f.label}>
      <Select
        value={state.params[f.key]}
        onChange={(e) => state.setParams({ [f.key]: e.target.value })}
      >
        <option value="">{f.any ?? t("filter.any")}</option>
        {f.options.map((o) => ("group" in o
          ? <optgroup key={o.group} label={o.group}>{o.options.map(option)}</optgroup>
          : option(o)))}
      </Select>
    </Field>
  );
}

/** A day box of a filter. What is half typed stays in the box; the
 *  list is only asked for a whole day, or for none. */
function DayFilter({ label, value, onChange }: {
  label: string; value: string; onChange: (day: string) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <Field label={label}>
      <DateInput
        value={draft ?? value}
        onChange={(e) => {
          const next = e.target.value;
          const whole = next === "" || isIsoDay(next);
          setDraft(whole ? null : next);
          if (whole) onChange(next);
        }}
      />
    </Field>
  );
}
