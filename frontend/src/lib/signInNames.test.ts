import { describe, expect, it } from "vitest";

import { signInNames } from "./signInNames";

describe("signInNames", () => {
  it("says an email that is also the username once, in any letters", () => {
    expect(signInNames({ username: "ana@x.com", email: "Ana@X.com" })).toBe("ana@x.com");
  });

  it("says an old username and the email", () => {
    expect(signInNames({ username: "ana_1", email: "ana@x.com" })).toBe("ana_1 · ana@x.com");
  });

  it("leaves out what the row says already", () => {
    expect(signInNames({ username: "ana@x.com", email: "ana@x.com" }, "ana@x.com")).toBe("");
    expect(signInNames({ username: "ana_1", email: null }, "Ana")).toBe("ana_1");
    // A name that only reads like the username does not hide what they
    // sign in with.
    expect(signInNames({ username: "ana", email: null }, "Ana")).toBe("ana");
  });
});
