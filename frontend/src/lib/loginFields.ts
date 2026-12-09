// The five fields every new login is made with (owner, 2026-12-06):
// the values, the form-side check (the same rules as the server's
// api/Modules/Auth/Services/new_login.py) and the server's refusals
// mapped onto the fields. Drawn by components/LoginFields.tsx.
import { t } from "../i18n";
import { translateServerMessage } from "../i18n/serverMessages";
import { addressErrors, EMPTY_ADDRESS, type AddressParts } from "./address";
import { ApiError } from "./api";

/** Name, email, phone, password and the address's US parts
 *  (lib/address.ts). */
export interface LoginFieldValues extends AddressParts {
  full_name: string;
  email: string;
  phone: string;
  password: string;
}
export type LoginFieldKey = keyof LoginFieldValues;

export const EMPTY_LOGIN: LoginFieldValues = {
  full_name: "", email: "", phone: "", password: "", ...EMPTY_ADDRESS,
};

/** Same as the server's `NEW_LOGIN_MIN_PASSWORD`. */
export const MIN_PASSWORD = 8;

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** The form-side email shape check every form shares (the server
 *  checks again): a new login, an invite, "Can sign in". */
export function looksLikeEmail(value: string): boolean {
  return EMAIL.test(value.trim());
}

/** The form-side check, the same rules the server keeps. `edit`: an
 *  existing login, where a blank password keeps the current one and
 *  the email is checked only when it can be changed. */
export function loginFieldErrors(
  v: LoginFieldValues,
  opts: { edit?: boolean; emailLocked?: boolean } = {},
): Partial<Record<LoginFieldKey, string>> {
  const out: Partial<Record<LoginFieldKey, string>> = {};
  if (!v.full_name.trim()) out.full_name = t("loginFields.nameNeeded");
  if (!opts.emailLocked) {
    if (!v.email.trim()) out.email = t("loginFields.emailNeeded");
    else if (!EMAIL.test(v.email.trim())) out.email = t("loginFields.emailBad");
  }
  const digits = v.phone.replace(/\D/g, "");
  if (v.phone.trim() && digits.length < 7) out.phone = t("loginFields.phoneBad");
  if ((!opts.edit || v.password) && v.password.length < MIN_PASSWORD) {
    out.password = t("loginFields.passwordShort", { n: String(MIN_PASSWORD) });
  }
  return { ...out, ...addressErrors(v) };
}

/** A refused save's field messages, in the person's language. Reads
 *  both shapes the server answers with — `{field_errors: {...}}` and
 *  `{field, message}` — and a 422's first Pydantic error, with
 *  `rename` turning a form's own key into a login field
 *  (`admin_email` → `email`). Keys it does not know are returned as
 *  they are, for the form's other fields. Null when the error names
 *  no field. */
export function serverFieldErrors(
  err: unknown, rename: Record<string, string> = {},
): Record<string, string> | null {
  if (!(err instanceof ApiError)) return null;
  const d = (err.body as { detail?: unknown } | null)?.detail;
  const out: Record<string, string> = {};
  const put = (field: string, message: string) => {
    out[rename[field] ?? field] = translateServerMessage(message, err.status);
  };
  if (d && typeof d === "object" && !Array.isArray(d)) {
    const o = d as { field_errors?: Record<string, string>; field?: string; message?: string };
    if (o.field_errors) for (const [k, v] of Object.entries(o.field_errors)) put(k, v);
    else if (o.field && o.message) put(o.field, o.message);
  } else if (Array.isArray(d) && d.length > 0) {
    const first = d[0] as { loc?: unknown[]; msg?: string };
    const loc = Array.isArray(first.loc) ? first.loc : [];
    if (loc.length > 1) put(String(loc[loc.length - 1]), first.msg || err.message);
  }
  return Object.keys(out).length ? out : null;
}
