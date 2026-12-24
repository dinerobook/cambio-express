import { useId, type ReactNode } from "react";

import { InfoTip } from "./InfoTip";
import styles from "./ChoiceCards.module.css";

export type ChoiceCard<T extends string> = {
  value: T;
  label: string;
  /** A few words saying what belongs under it. */
  example?: string;
};

/** One answer out of a handful, each a big button with its example.
 *
 *  For a question a first-time person must understand to answer
 *  ("Does its money come in or go out?"), where a dropdown would hide the
 *  answers and an example says more than the word (UI-STANDARDS §1).
 *  Real radio inputs underneath: arrow keys move, a screen reader
 *  says "2 of 6", and the dot (not colour alone) marks the choice.
 *  It draws its own label, hint and error like a `<Field>`, which
 *  cannot hold it: a Field is one `<label>`, and so is every card.
 */
export function ChoiceCards<T extends string>({
  label, tip, hint, error, value, onChange, options, disabled = false,
}: {
  label: string;
  tip?: string;
  hint?: ReactNode;
  error?: ReactNode;
  /** "" = nothing chosen yet. */
  value: T | "";
  onChange: (next: T) => void;
  options: ChoiceCard<T>[];
  disabled?: boolean;
}) {
  const id = useId();
  const describedBy = [hint && `${id}-hint`, error && `${id}-error`]
    .filter(Boolean).join(" ") || undefined;
  return (
    <div className={error ? "ds-field ds-field--invalid" : "ds-field"}>
      <span className="ds-field__label" id={`${id}-label`}>
        {label}
        {tip && <InfoTip text={tip} />}
      </span>
      {/* Above the cards: below them it is off a phone's screen. */}
      {hint && <span id={`${id}-hint`} className="ds-field__hint">{hint}</span>}
      <div
        className={styles.cards} role="radiogroup" aria-label={label}
        aria-describedby={describedBy} aria-invalid={error ? true : undefined}
      >
        {options.map((option, i) => (
          <label
            key={option.value}
            className={option.value === value ? `${styles.card} ${styles.on}` : styles.card}
          >
            <input
              type="radio" name={id} value={option.value} className={styles.dot}
              checked={option.value === value} disabled={disabled}
              aria-label={option.label}
              aria-describedby={option.example ? `${id}-ex-${i}` : undefined}
              onChange={() => onChange(option.value)}
            />
            <span className={styles.words}>
              <span className={styles.label}>{option.label}</span>
              {option.example && (
                <span id={`${id}-ex-${i}`} className={styles.example}>{option.example}</span>
              )}
            </span>
          </label>
        ))}
      </div>
      {error && <span id={`${id}-error`} className="ds-field__error">{error}</span>}
    </div>
  );
}
