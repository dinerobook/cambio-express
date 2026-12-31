import type { ReactNode, Ref } from "react";

import { useFieldControl } from "./fieldContext";
import styles from "./SegmentedControl.module.css";

/** One of two-to-four values of a field, every option in view.
 *
 *  For a choice that is not a boolean and where seeing both sides is
 *  the point ("Add" / "Subtract"): one click instead of a two-option
 *  dropdown's two (UI-STANDARDS §1). A boolean stays a `<Checkbox>`
 *  or `<Switch>`; three or more values that need no side-by-side
 *  reading stay a `<Select>`; modes that swap what is shown below are
 *  `<TabsButton>`.
 *
 *  Each option is a real button carrying `aria-pressed`, so the
 *  choice is announced and never told by colour alone: the pressed
 *  one also gains weight and a ring. The group needs a name
 *  (`aria-label`) because the options alone do not say what they
 *  set. Under a label it sits in a `<Field group>`, whose hint and
 *  error are read out with it.
 *
 *  ```tsx
 *  <SegmentedControl
 *    aria-label="Effect of Lottery paid out on its line"
 *    value={effect} onChange={setEffect}
 *    options={[{ value: 1, label: "Add" }, { value: -1, label: "Subtract" }]}
 *  />
 *  ```
 */
export function SegmentedControl<T extends string | number>({
  value, onChange, options, disabled = false, fullWidth = false,
  boxes = false, ref, "aria-label": ariaLabel,
}: {
  value: T;
  onChange: (next: T) => void;
  /** `icon`: before the word, never instead of it. `tone: "warning"`:
   *  pressed, it is amber, for the side that takes away. */
  options: {
    value: T; label: ReactNode; icon?: ReactNode; tone?: "warning";
  }[];
  disabled?: boolean;
  /** Fill the container, the options sharing it equally. */
  fullWidth?: boolean;
  /** Each option a box of its own: for a first choice that starts with
   *  nothing pressed, so both read as buttons. */
  boxes?: boolean;
  /** The group, for a form that sends the person back to it. */
  ref?: Ref<HTMLDivElement>;
  "aria-label": string;
}) {
  const field = useFieldControl();
  return (
    <div
      ref={ref}
      className={[
        styles.group, fullWidth && styles.full, boxes && styles.boxes,
      ].filter(Boolean).join(" ")}
      role="group"
      aria-label={ariaLabel}
      aria-describedby={field?.describedBy}
      data-options={options.length}
    >
      {options.map((option) => (
        <button
          key={String(option.value)}
          type="button"
          className={styles.option}
          disabled={disabled}
          data-tone={option.tone}
          aria-pressed={option.value === value}
          onClick={() => {
            if (option.value !== value) onChange(option.value);
          }}
        >
          {option.icon}
          {option.label}
        </button>
      ))}
    </div>
  );
}
