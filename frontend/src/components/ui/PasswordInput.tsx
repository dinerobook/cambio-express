import { useState, type InputHTMLAttributes } from "react";

import { useT } from "../../i18n";
import { Input } from "./Input";
import styles from "./PasswordInput.module.css";

/** The ONE password box (UI-STANDARDS §1 "Fields"): the kit `<Input>`
 *  with an eye button that shows or hides what was typed, so a person
 *  can check a long password before saving it. Every password field in
 *  the app uses it; never a bare `<Input type="password">`.
 *
 *  Inside a `<Field>` it is labelled and described by the field as any
 *  input is. The eye is a real button (keyboard, `aria-pressed`) and
 *  never submits the form. */
export function PasswordInput({
  className, style, disabled, ...rest
}: Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  const t = useT();
  const [shown, setShown] = useState(false);
  return (
    <span className={styles.wrap}>
      <Input
        {...rest}
        disabled={disabled}
        type={shown ? "text" : "password"}
        className={[styles.input, className].filter(Boolean).join(" ")}
        style={style}
      />
      <button
        type="button"
        className={styles.eye}
        aria-label={shown ? t("password.hide") : t("password.show")}
        aria-pressed={shown}
        title={shown ? t("password.hide") : t("password.show")}
        disabled={disabled}
        onClick={() => setShown((v) => !v)}
      >
        {shown ? <EyeOffIcon /> : <EyeIcon />}
      </button>
    </span>
  );
}

/** What a new password must be, ticked off live as the person types
 *  (owner, 2026-12-09: the PaceUI password page). Only the server's
 *  real rule (at least `min` characters) and, where there is a second
 *  box, that both match — never a rule the server does not enforce. */
export function PasswordRules({
  value, confirm, min = 8,
}: {
  value: string;
  /** The "confirm" box's text; leave out when there is none. */
  confirm?: string;
  min?: number;
}) {
  const t = useT();
  const rules = [
    { ok: value.length >= min, label: t("password.ruleMin", { n: String(min) }) },
    ...(confirm === undefined ? [] : [{
      ok: value.length > 0 && value === confirm,
      label: t("password.ruleMatch"),
    }]),
  ];
  return (
    <ul className={styles.rules} aria-live="polite">
      {rules.map((r) => (
        <li key={r.label} className={styles.rule} data-ok={r.ok}>
          <span className={styles.mark} aria-hidden>{r.ok ? <CheckIcon /> : <DotIcon />}</span>
          <span>{r.label}</span>
          <span className={styles.srOnly}>
            {r.ok ? t("password.ruleMet") : t("password.ruleNotMet")}
          </span>
        </li>
      ))}
    </ul>
  );
}

const svg = {
  width: 16, height: 16, viewBox: "0 0 24 24", fill: "none",
  stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const, "aria-hidden": true,
};

function EyeIcon() {
  return (
    <svg {...svg}>
      <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}

function EyeOffIcon() {
  return (
    <svg {...svg}>
      <path d="M17.94 17.94A10.07 10.07 0 0 1 12 19c-6.5 0-10-7-10-7a18.5 18.5 0 0 1 5.06-5.94" />
      <path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c6.5 0 10 7 10 7a18.5 18.5 0 0 1-2.16 3.19" />
      <path d="M14.12 14.12a3 3 0 1 1-4.24-4.24" />
      <path d="M2 2l20 20" />
    </svg>
  );
}

function CheckIcon() {
  return <svg {...svg} width={14} height={14}><path d="M20 6 9 17l-5-5" /></svg>;
}

function DotIcon() {
  return <svg {...svg} width={14} height={14}><circle cx="12" cy="12" r="4" /></svg>;
}
