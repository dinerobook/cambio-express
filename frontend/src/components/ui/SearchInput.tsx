import type { Ref } from "react";

import { useT } from "../../i18n";
import { Input } from "./Input";
import styles from "./SearchInput.module.css";

/** The one search box: a magnifier, then what is typed. <FilterBar>
 *  draws it for every list; a page or popup that narrows something
 *  else (the reports, a store picker) renders it itself. */
export function SearchInput({
  value, onChange, placeholder, label, autoFocus, ref,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  /** Its accessible name, when "Search" says too little. */
  label?: string;
  autoFocus?: boolean;
  ref?: Ref<HTMLInputElement>;
}) {
  const t = useT();
  return (
    <div className={styles.root}>
      <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
        <circle cx="11" cy="11" r="7" />
        <line x1="16.5" y1="16.5" x2="21" y2="21" />
      </svg>
      <Input
        ref={ref}
        type="search" autoComplete="off" spellCheck={false}
        autoFocus={autoFocus}
        aria-label={label ?? t("filter.search")}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        // Enter looks; it does not send the form the box sits in.
        onKeyDown={(e) => { if (e.key === "Enter") e.preventDefault(); }}
      />
    </div>
  );
}
