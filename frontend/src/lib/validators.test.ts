import { describe, it, expect } from "vitest";

import {
  firstError,
  isValidPhone,
  zEmailOptional,
  zPhoneOptional,
} from "./validators";

describe("email validators", () => {
  it("zEmailOptional allows empty but rejects malformed", () => {
    expect(firstError(zEmailOptional, "")).toBeNull();
    expect(firstError(zEmailOptional, "ada@example.com")).toBeNull();
    expect(firstError(zEmailOptional, "not-an-email")).toBe(
      "Enter a valid email address",
    );
    expect(firstError(zEmailOptional, "a@b")).toBe("Enter a valid email address");
  });
});

describe("phone validators", () => {
  it("isValidPhone enforces per-country rules (US = 10 digits)", () => {
    // Valid US number in E.164 + national forms.
    expect(isValidPhone("+13105551234")).toBe(true);
    expect(isValidPhone("3105551234", "US")).toBe(true);
    // Too short for the US.
    expect(isValidPhone("555", "US")).toBe(false);
    expect(isValidPhone("+1555")).toBe(false);
    // A valid Mexican number under MX rules.
    expect(isValidPhone("+525555555555")).toBe(true);
    expect(isValidPhone("")).toBe(false);
  });

  it("zPhoneOptional allows empty, rejects invalid, accepts valid E.164", () => {
    expect(firstError(zPhoneOptional, "")).toBeNull();
    expect(firstError(zPhoneOptional, "+13105551234")).toBeNull();
    expect(firstError(zPhoneOptional, "+1555")).toBe(
      "Enter a valid phone number",
    );
  });
});
