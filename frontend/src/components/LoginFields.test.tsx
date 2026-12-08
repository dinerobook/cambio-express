import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { LoginFields } from "./LoginFields";
import {
  EMPTY_LOGIN, loginFieldErrors, serverFieldErrors, type LoginFieldValues,
} from "../lib/loginFields";
import { ApiError } from "../lib/api";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// The five fields every new login is made with, wherever it is made
// (owner, 2026-12-06): full name and email required, phone and
// address optional, a password of 8 or more. The store's user form,
// the staff form, Add store and sign-up all draw this block.

function Harness({ edit = false, emailLocked = false }: { edit?: boolean; emailLocked?: boolean }) {
  const [v, setV] = useState<LoginFieldValues>(
    emailLocked ? { ...EMPTY_LOGIN, email: "old@shop.com", phone: "5550100" } : EMPTY_LOGIN,
  );
  return (
    <LoginFields
      value={v}
      onChange={setV}
      errors={loginFieldErrors(v, { edit, emailLocked })}
      edit={edit}
      emailLocked={emailLocked}
      signInName="oldname"
    />
  );
}

describe("LoginFields", () => {
  it("asks the same five fields, name and email required, address optional", async () => {
    render(<Harness />);
    for (const label of [/^Full name/, /^Email/, /^Phone/, /^Address line 1/, /^City/, /^State/, /^ZIP code/, /^Password/]) {
      expect(screen.getByLabelText(label)).toBeInTheDocument();
    }
    expect(screen.getByLabelText(/^Full name/)).toHaveAttribute("aria-required", "true");
    expect(screen.getByLabelText(/^Email/)).toHaveAttribute("aria-required", "true");
    expect(screen.getByLabelText(/^Address line 1/)).not.toHaveAttribute("aria-required", "true");
    // The address is the US parts, with the browser's autofill names.
    expect(screen.getByLabelText(/^Address line 1/)).toHaveAttribute("autocomplete", "address-line1");
    expect(screen.getByLabelText(/^Address line 2/)).toHaveAttribute("autocomplete", "address-line2");
    expect(screen.getByLabelText(/^City/)).toHaveAttribute("autocomplete", "address-level2");
    expect(screen.getByLabelText(/^State/)).toHaveAttribute("autocomplete", "address-level1");
    expect(screen.getByLabelText(/^ZIP code/)).toHaveAttribute("autocomplete", "postal-code");
    expect(screen.getByLabelText(/^Phone/)).not.toHaveAttribute("aria-required", "true");
  });

  it("checks each field the way the server does", () => {
    expect(loginFieldErrors(EMPTY_LOGIN)).toEqual({
      full_name: "Enter the person's full name.",
      email: "An email address is required. It is how this person signs in.",
      password: "Use at least 8 characters.",
    });
    expect(loginFieldErrors({
      ...EMPTY_LOGIN, full_name: "Ana", email: "ana@", phone: "12", password: "longenough",
    })).toEqual({
      email: "Enter a valid email address.",
      phone: "Enter a valid phone number.",
    });
    expect(loginFieldErrors({
      ...EMPTY_LOGIN, full_name: "Ana", email: "ana@shop.com", password: "longenough",
    })).toEqual({});
    // A state off the USPS list and a ZIP that is not 5 or 9 digits.
    expect(loginFieldErrors({
      ...EMPTY_LOGIN, full_name: "Ana", email: "ana@shop.com", password: "longenough",
      state: "ZZ", zip_code: "7700",
    })).toEqual({
      state: "Pick a US state.",
      zip_code: "Enter a 5-digit ZIP code, or ZIP+4 (12345-6789).",
    });
    expect(loginFieldErrors({
      ...EMPTY_LOGIN, full_name: "Ana", email: "ana@shop.com", password: "longenough",
      address: "123 Main St", city: "Houston", state: "TX", zip_code: "77001-1234",
    })).toEqual({});
  });

  it("keeps the password on an edit when it is left blank", () => {
    expect(loginFieldErrors(
      { ...EMPTY_LOGIN, full_name: "Ana", email: "ana@shop.com" }, { edit: true },
    )).toEqual({});
  });

  it("shows a locked login's sign-in name and phone without letting them be typed", async () => {
    render(<Harness edit emailLocked />);
    expect(screen.getByLabelText(/^Signs in with/)).toHaveValue("oldname");
    expect(screen.getByLabelText(/^Phone/)).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/^Address line 1/), "1 Main St");
    expect(screen.getByLabelText(/^Address line 1/)).toHaveValue("1 Main St");
    expect(screen.getByLabelText(/^New password/)).toBeInTheDocument();
  });

  it("maps the server's refusals onto the fields, both shapes", () => {
    expect(serverFieldErrors(new ApiError(409, "x", {
      detail: { field_errors: { email: "Another login already uses this email." } },
    }))).toEqual({ email: "Another login already uses this email." });
    expect(serverFieldErrors(new ApiError(409, "x", {
      detail: { field: "admin_email", message: "Another login already uses this email." },
    }), { admin_email: "email" })).toEqual({ email: "Another login already uses this email." });
    expect(serverFieldErrors(new ApiError(500, "boom", null))).toBeNull();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    render(<Harness />);
    expect(screen.getByLabelText(/^Nombre completo/)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Dirección, línea 1/)).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["loginFields."])).toEqual([]);
    expect(serverFieldErrors(new ApiError(409, "x", {
      detail: { field_errors: { email: "Another login already uses this email." } },
    }))).toEqual({ email: "Otro usuario ya usa este correo." });
  });
});
