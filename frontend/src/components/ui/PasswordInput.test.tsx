import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";

import { Field } from "./Field";
import { PasswordInput, PasswordRules } from "./PasswordInput";
import { setLanguage } from "../../i18n";
import { englishLeftovers } from "../../test/i18n";

// The one password box: an eye shows or hides what was typed, and
// the rules under a new password tick off as the person types
// (owner, 2026-12-09, after the PaceUI study).

function NewPassword() {
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  return (
    <form>
      <Field label="New password">
        <PasswordInput value={pw} onChange={(e) => setPw(e.target.value)} />
      </Field>
      <Field label="Confirm">
        <PasswordInput value={again} onChange={(e) => setAgain(e.target.value)} />
      </Field>
      <PasswordRules value={pw} confirm={again} />
    </form>
  );
}

describe("<PasswordInput>", () => {
  it("is labelled by its field, hidden at first, and the eye shows and hides it", async () => {
    render(<NewPassword />);
    const box = screen.getByLabelText("New password");
    expect(box).toHaveAttribute("type", "password");
    const [eye] = screen.getAllByRole("button", { name: "Show password" });
    expect(eye).toHaveAttribute("aria-pressed", "false");
    expect(eye).toHaveAttribute("type", "button");
    await userEvent.click(eye);
    expect(box).toHaveAttribute("type", "text");
    expect(eye).toHaveAccessibleName("Hide password");
    expect(eye).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(eye);
    expect(box).toHaveAttribute("type", "password");
  });

  it("ticks the rules off as the person types", async () => {
    render(<NewPassword />);
    const rules = screen.getByRole("list");
    const rule = (name: RegExp) => within(rules).getByText(name).closest("li")!;
    expect(rule(/At least 8 characters/)).toHaveAttribute("data-ok", "false");
    expect(rule(/Both passwords match/)).toHaveAttribute("data-ok", "false");
    await userEvent.type(screen.getByLabelText("New password"), "longenough");
    expect(rule(/At least 8 characters/)).toHaveAttribute("data-ok", "true");
    await userEvent.type(screen.getByLabelText("Confirm"), "longenough");
    expect(rule(/Both passwords match/)).toHaveAttribute("data-ok", "true");
  });

  it("shows only the length rule when there is no second box", () => {
    render(<PasswordRules value="" />);
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    try {
      render(<NewPassword />);
      expect(screen.getAllByRole("button", { name: "Mostrar contraseña" })).toHaveLength(2);
      expect(screen.getByText("Al menos 8 caracteres")).toBeInTheDocument();
      expect(englishLeftovers(document.body, ["password."])).toEqual([]);
    } finally {
      setLanguage("en");
    }
  });
});
