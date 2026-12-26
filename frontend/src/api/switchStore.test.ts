import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { afterMemberLogin, rememberedStoreId } from "./switchStore";
import { getCurrentIdentity } from "../lib/auth";
import { fakeDeskApp, leaveDeskApp } from "../test/deskApp";
import { callsTo, mockFetch, type MockResponse } from "../test/fetchMock";
import { signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";

// Right after a sign-in: which store a person who works at several is
// in (Auth INVARIANTS "Store members", "Signing in to Check Desk").

const KEY = "db.owner_active_store";
const row = (store_id: number, is_current = false) => ({
  store_id, name: `Store ${store_id}`, slug: `s${store_id}`, address: "", is_current, is_home: is_current,
});

function serve(stores: unknown[], switched: MockResponse = {
  body: { ...TEST_ADMIN, role: "admin", store_id: 2, store_name: "Store 2" },
}) {
  return mockFetch({
    "GET /api/v2/auth/my-stores": { body: { stores } },
    "POST /api/v2/auth/switch-store": switched,
  });
}

beforeEach(() => {
  window.localStorage.removeItem(KEY);
  signInAs({ role: "admin", store_id: 1 });
});
afterEach(leaveDeskApp);

describe("after a sign-in on the website", () => {
  it("leaves someone with one store where they are", async () => {
    const calls = serve([]);
    expect(await afterMemberLogin()).toBe("none");
    expect(calls[0].path).toBe("/api/v2/auth/my-stores");
    expect(rememberedStoreId()).toBeNull();
  });

  it("asks which store, once there are more and none is remembered", async () => {
    serve([row(1, true), row(2)]);
    expect(await afterMemberLogin()).toBe("pick");
  });

  it("goes back to the store this computer remembers", async () => {
    window.localStorage.setItem(KEY, "2");
    const calls = serve([row(1, true), row(2)]);
    expect(await afterMemberLogin()).toBe("none");
    expect(callsTo(calls, "POST /api/v2/auth/switch-store")[0].body).toEqual({ store_id: 2 });
    expect(getCurrentIdentity()?.store_id).toBe(2);
  });

  it("asks again when the remembered store refuses", async () => {
    window.localStorage.setItem(KEY, "2");
    serve([row(1, true), row(2)], { status: 403, body: { detail: "No." } });
    expect(await afterMemberLogin()).toBe("pick");
    expect(getCurrentIdentity()?.store_id).toBe(1);
  });

  it("asks nothing of a platform login, and survives a failed list", async () => {
    signInAs({ role: "superadmin", store_id: null });
    const calls = serve([row(1), row(2)]);
    expect(await afterMemberLogin()).toBe("none");
    expect(calls).toHaveLength(0);
    signInAs({ role: "admin", store_id: 1 });
    mockFetch({ "GET /api/v2/auth/my-stores": { status: 500, body: {} } });
    expect(await afterMemberLogin()).toBe("none");
  });
});

describe("after a sign-in in the Check Desk app", () => {
  beforeEach(() => { fakeDeskApp(); });

  it("asks only for the stores with check cashing, and remembers the one it landed in", async () => {
    // A refresh would otherwise go back to the login's own store, which
    // may have no check cashing.
    signInAs({ role: "admin", store_id: 7 });
    const calls = serve([]);
    expect(await afterMemberLogin()).toBe("none");
    expect(calls[0].path).toBe("/api/v2/auth/my-stores?app=check_desk");
    expect(rememberedStoreId()).toBe(7);
  });

  it("asks which one when several have it, and forgets a store that no longer does", async () => {
    window.localStorage.setItem(KEY, "9");
    serve([row(1, true), row(2)]);
    expect(await afterMemberLogin()).toBe("pick");
    expect(rememberedStoreId()).toBe(1);
  });

  it("goes back to the remembered store that has it", async () => {
    window.localStorage.setItem(KEY, "2");
    serve([row(1, true), row(2)]);
    expect(await afterMemberLogin()).toBe("none");
    expect(getCurrentIdentity()?.store_id).toBe(2);
  });
});
