import { AddressFields } from "./AddressFields";
import { Field, Input } from "./ui";
import { t, useT } from "../i18n";
import styles from "./LoginFields.module.css";
import {
  MIN_PASSWORD, type LoginFieldKey, type LoginFieldValues,
} from "../lib/loginFields";

/** The five fields every new login is made with, wherever it is made
 *  (owner, 2026-12-06: "users jo ban rae Kahi per bhi sub ki form
 *  field same rakho AUR address ko option rakhna. email toh lazmi
 *  required ho"): full name, email (required — the person signs in
 *  with it), phone and address (optional), password. The store's
 *  user form, the superadmin's staff form, Add store and sign-up all
 *  render this one block; the server checks the same rules
 *  (`api/Modules/Auth/Services/new_login.py`). UI-STANDARDS §1. */
export function LoginFields({
  value, onChange, errors = {}, disabled = false, edit = false,
  emailLocked = false, signInName, emailHint, emailLockedHint,
}: {
  value: LoginFieldValues;
  onChange: (next: LoginFieldValues, changed: LoginFieldKey) => void;
  /** One message per field, from `loginFieldErrors` or the server. */
  errors?: Partial<Record<LoginFieldKey, string | null | undefined>>;
  disabled?: boolean;
  /** An existing login: the password is "new password", blank keeps it. */
  edit?: boolean;
  /** The sign-in name cannot change here: shown, not typed (the
   *  phone too, since a store login also signs in with it). */
  emailLocked?: boolean;
  /** What a locked login signs in with (an old login may have a
   *  username or phone rather than its email). */
  signInName?: string;
  /** Replaces the email's help text (an older login that signs in
   *  with a username says so). */
  emailHint?: string;
  /** A login being MADE with a fixed email (a store invite's sign-up
   *  link): the email is shown with this hint and the phone stays
   *  typeable. */
  emailLockedHint?: string;
}) {
  // An existing login's phone also signs it in, so it is locked with
  // the email; a new login with a fixed email still types its phone.
  const phoneLocked = emailLocked && emailLockedHint == null;
  useT(); // re-render on a language switch
  const set = (key: LoginFieldKey) => (e: { target: { value: string } }) =>
    onChange({ ...value, [key]: e.target.value }, key);
  const a = {
    address: value.address, address_line2: value.address_line2,
    city: value.city, state: value.state, zip_code: value.zip_code,
  };
  return (
    <div className={styles.grid}>
      <Field label={t("loginFields.fullName")} required error={errors.full_name ?? undefined}>
        <Input
          value={value.full_name}
          maxLength={120}
          autoComplete="off"
          placeholder={t("loginFields.fullNamePlaceholder")}
          onChange={set("full_name")}
          disabled={disabled}
        />
      </Field>
      {emailLocked ? (
        <Field label={t("loginFields.signsInWith")} hint={emailLockedHint ?? t("loginFields.signsInWithHint")}>
          <Input value={signInName ?? value.email} disabled readOnly />
        </Field>
      ) : (
        <Field
          label={t("loginFields.email")}
          required
          hint={emailHint ?? t("loginFields.emailHint")}
          error={errors.email ?? undefined}
        >
          <Input
            type="email"
            value={value.email}
            maxLength={255}
            autoComplete="off"
            placeholder="maria.lopez@store.com"
            onChange={set("email")}
            disabled={disabled}
          />
        </Field>
      )}
      <Field
        label={t("loginFields.phone")}
        hint={phoneLocked ? t("loginFields.contactLockedHint") : t("loginFields.optional")}
        error={errors.phone ?? undefined}
      >
        <Input
          type="tel"
          value={value.phone}
          maxLength={40}
          autoComplete="off"
          placeholder="(555) 123-4567"
          onChange={set("phone")}
          disabled={disabled || phoneLocked}
          readOnly={phoneLocked}
        />
      </Field>
      <Field
        label={edit ? t("loginFields.newPassword") : t("loginFields.password")}
        required={!edit}
        hint={edit
          ? t("loginFields.newPasswordHint")
          : t("loginFields.passwordHint", { n: String(MIN_PASSWORD) })}
        error={errors.password ?? undefined}
      >
        <Input
          type="password"
          value={value.password}
          maxLength={200}
          autoComplete="new-password"
          onChange={set("password")}
          disabled={disabled}
        />
      </Field>
      <div className={styles.wide}>
        <AddressFields
          value={a}
          onChange={(next, key) => onChange({ ...value, ...next }, key)}
          errors={errors}
          disabled={disabled}
          hint={t("loginFields.optional")}
        />
      </div>
    </div>
  );
}

