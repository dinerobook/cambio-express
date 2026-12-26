import type { ReactNode, Ref } from "react";

import { Button, Field, Input } from "./ui";
import styles from "./ScanBox.module.css";

/** The big scan-code box with its button, the first thing on the item
 *  page and on a category's or price group's. A barcode scanner types
 *  the code and presses Enter; a person may type it and press the
 *  button. `children` sit after the button, on the same row. */
export function ScanBox({
  label, value, onChange, onEnter, button, placeholder, required,
  busy = false, ref, children,
}: {
  label: string;
  value: string;
  onChange: (next: string) => void;
  onEnter: () => void;
  button: string;
  placeholder: string;
  required?: boolean;
  busy?: boolean;
  /** The row; its first input is the scan box. */
  ref?: Ref<HTMLDivElement>;
  children?: ReactNode;
}) {
  return (
    <div ref={ref} className={styles.row}>
      <Field label={label} required={required}>
        <Input
          type="text" value={value} maxLength={30} className={styles.input}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            onEnter();
          }}
        />
      </Field>
      <Button
        size="lg" tone="secondary" className={styles.button}
        busy={busy} disabled={!value.trim()} onClick={onEnter}
      >
        {button}
      </Button>
      {children}
    </div>
  );
}
