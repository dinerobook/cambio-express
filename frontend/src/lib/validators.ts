// Shared field-validation library (system-wide standard).
//
// One source of truth for the rules every form reuses, so "email must
// look like an email" or "phone must be a valid number" is defined once
// and applied everywhere. Built on Zod (the project's form-validation
// standard) so it plugs into both stacks in the codebase:
//
//   * react-hook-form forms → pass a composed schema to `zodResolver`.
//   * plain useState forms   → call `<schema>.safeParse(value)` inline
//     and drop `.error.issues[0].message` into the field's error slot.
//
// Phone validation is backed by libphonenumber-js so per-country rules
// (US = 10 digits, other countries = their own formats) come for free —
// see `PhoneField` for the matching input component. The canonical wire
// format for a phone value is E.164 ("+13105551234") or "" when empty.

import { z } from "zod";
import { isValidPhoneNumber, type CountryCode } from "libphonenumber-js";

// ── Strings ────────────────────────────────────────────────

// Pragmatic email shape — one @, a dot in the domain, no spaces. We
// deliberately don't chase the full RFC 5322 grammar; the real
// deliverability check is the server + the confirmation email.
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Valid email, or empty (optional field). */
export const zEmailOptional = z
  .string()
  .trim()
  .refine((v) => v === "" || EMAIL_RE.test(v), {
    message: "Enter a valid email address",
  });

// ── Phone ──────────────────────────────────────────────────

/** True when `value` is a valid phone number. E.164 strings (leading
 *  "+") are validated globally; bare national strings are validated
 *  against `country`. Never throws. */
export function isValidPhone(
  value: string,
  country: CountryCode = "US",
): boolean {
  if (!value) return false;
  try {
    return value.startsWith("+")
      ? isValidPhoneNumber(value)
      : isValidPhoneNumber(value, country);
  } catch {
    return false;
  }
}

/** Valid phone (E.164) or empty — the common optional-contact case. */
export const zPhoneOptional = z
  .string()
  .trim()
  .refine((v) => v === "" || isValidPhone(v), {
    message: "Enter a valid phone number",
  });

// ── Helpers for plain (non-RHF) forms ──────────────────────

/** Run a single schema against a value and return the first error
 *  message, or null when valid. Ergonomic for the useState +
 *  fieldErrors pattern: `setError("email", firstError(zEmailOptional, v))`. */
export function firstError(
  schema: z.ZodType,
  value: unknown,
): string | null {
  const res = schema.safeParse(value);
  return res.success ? null : (res.error.issues[0]?.message ?? "Invalid value");
}
