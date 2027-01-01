import type { CSSProperties, ReactNode } from "react";

/** Boolean toggle — semantically identical to `<Checkbox>` but
 *  visually a slide switch.  Use for preference / on-off
 *  settings where the visual affordance "I'm flipping a switch"
 *  reads better than "I'm checking a box".
 *
 *  Examples in our codebase: enforce_business_hours,
 *  require_passkey, require_geofence, light/dark theme
 *  preference.  Reach for `<Checkbox>` instead when the control
 *  feels like an item-selection ("Include this in the export?").
 *
 *  Implemented as a native `<input type="checkbox">` under the
 *  hood so form-libraries + native validation hooks Just Work.
 *  The visible UI is CSS-painted; the input is offscreen but
 *  remains keyboard-focusable.
 */
export function Switch({
  checked, defaultChecked, onChange, disabled, name,
  children, style,
  "aria-describedby": describedBy,
  "aria-label": ariaLabel,
}: {
  checked?: boolean;
  defaultChecked?: boolean;
  onChange?: (next: boolean) => void;
  disabled?: boolean;
  name?: string;
  /** Label rendered next to the switch.  Pass null/undefined
   *  for an unlabelled switch (rare — usually paired with a
   *  separate `<Field>` label; give it an `aria-label`). */
  children?: ReactNode;
  style?: CSSProperties;
  "aria-describedby"?: string;
  /** Accessible name for label-less use. */
  "aria-label"?: string;
}) {
  return (
    <label
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: "0.6rem",
        cursor: disabled ? "not-allowed" : "pointer",
        opacity: disabled ? 0.55 : 1,
        ...style,
      }}
    >
      {/* ui.css paints the track and the thumb from the input's own
          state, so a switch with only `defaultChecked` moves too. */}
      <span className="ds-switch__track">
        <input
          type="checkbox"
          role="switch"
          checked={checked}
          defaultChecked={defaultChecked}
          onChange={(e) => onChange?.(e.target.checked)}
          disabled={disabled}
          name={name}
          aria-describedby={describedBy}
          aria-label={ariaLabel}
        />
        <span className="ds-switch__thumb" aria-hidden="true" />
      </span>
      {children != null && <span>{children}</span>}
    </label>
  );
}
