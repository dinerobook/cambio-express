import type { ReactNode } from "react";

import { Button, Field, Select } from "./ui";
import styles from "./PickOrAdd.module.css";
import { t, useT } from "../i18n";

/** A picker of one of the store's lists (a vendor, a department, a
 *  category), with the button that adds to that list beside it. The one
 *  way a form does it (UI-STANDARDS §2 "A form never dead-ends"): never
 *  an "add" hidden among the picker's choices. */
export function PickOrAdd({
  label, value, onChange, rows, add, onAdd, name, required = false, none,
  error, hint, disabled = false, inPopup = false,
}: {
  label: string;
  /** A row's id; "" while nothing is picked. */
  value: string;
  onChange: (next: string) => void;
  rows: { id: number | string; name: string }[];
  /** The button's word: "+ Add vendor". */
  add: string;
  /** Left out for who may not add one: no button then. */
  onAdd?: () => void;
  name?: string;
  /** One must be picked. */
  required?: boolean;
  /** What picking nothing is called; left out, it is no answer. */
  none?: string;
  error?: string;
  hint?: ReactNode;
  disabled?: boolean;
  /** It stands in a `<Modal>`'s form. */
  inPopup?: boolean;
}) {
  useT(); // re-render on a language switch
  // One that is gone from the list is not "the first of the list".
  const listed = rows.some((r) => String(r.id) === value);
  const picker = (
    <Field label={label} hint={hint} error={error} required={required}>
      <Select
        name={name} value={listed ? value : ""} required={required} disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      >
        <option value="" disabled={none == null}>
          {none ?? t("common.selectPlaceholder")}
        </option>
        {rows.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
      </Select>
    </Field>
  );
  if (!onAdd) return picker;
  return (
    <div className={inPopup ? `${styles.box} ${styles.inPopup}` : styles.box}>
      <div className={styles.pick}>
        {picker}
        <Button tone="secondary" className={styles.add} disabled={disabled} onClick={onAdd}>{add}</Button>
      </div>
    </div>
  );
}
