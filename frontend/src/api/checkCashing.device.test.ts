import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fakeDeskApp, leaveDeskApp } from "../test/deskApp";
import { mockFetch, type MockHandler } from "../test/fetchMock";
import { signInAs } from "../test/renderRoute";

// Every check cashing call first makes sure the server has a recent
// signature from this computer (CheckCashing INVARIANTS "One computer").

const BASE = "/api/v2/check-cashing";
const DEVICE = {
  state: "this", name: "Front", activated_at: "", activated_by: "",
  last_seen_at: "", next_move_at: "",
};
const SIGNED = { ok: true, public_key: "PUB", signature: "SIG" };

let api: typeof import("./checkCashing");

function routes(over: Record<string, MockHandler> = {}) {
  return mockFetch({
    [`GET ${BASE}/device/challenge`]: { body: { challenge: "abc" } },
    [`POST ${BASE}/device/prove`]: { body: DEVICE },
    [`POST ${BASE}/device/activate`]: { body: DEVICE },
    [`POST ${BASE}/device/switch-off`]: { body: { ...DEVICE, state: "none" } },
    [`POST ${BASE}/customers/1/reveal-tin`]: { body: { tin: "1" } },
    ...over,
  });
}
const seen = (calls: { method: string; path: string }[]) =>
  calls.map((c) => c.path.replace(BASE, ""));

beforeEach(async () => {
  vi.resetModules(); // the last proof is kept in the module
  signInAs({ permissions: ["check_cashing.read"] });
  api = await import("./checkCashing");
});

afterEach(() => {
  leaveDeskApp();
  vi.useRealTimers();
});

describe("this computer's proof", () => {
  it("goes before the first call, and is reused while recent", async () => {
    const sent = fakeDeskApp((m) => (m.type === "device.sign" ? SIGNED : null));
    const calls = routes();
    await Promise.all([api.revealTin(1), api.revealTin(1)]);
    expect(seen(calls)).toEqual([
      "/device/challenge", "/device/prove", "/customers/1/reveal-tin", "/customers/1/reveal-tin",
    ]);
    expect(sent).toEqual([expect.objectContaining({ type: "device.sign", challenge: "abc" })]);
    expect(calls[1].body).toEqual({ public_key: "PUB", signature: "SIG", challenge: "abc" });

    // Later (or after the PC slept) it proves itself again by itself.
    vi.spyOn(Date, "now").mockReturnValue(Date.now() + 6 * 60_000);
    await api.revealTin(1);
    expect(seen(calls).slice(4)).toEqual([
      "/device/challenge", "/device/prove", "/customers/1/reveal-tin",
    ]);
    vi.restoreAllMocks();
  });

  it("tries again on the next call when it could not be done", async () => {
    fakeDeskApp(() => SIGNED);
    let down = true;
    const calls = routes({
      [`GET ${BASE}/device/challenge`]: () => (down ? { status: 503 } : { body: { challenge: "abc" } }),
    });
    await api.revealTin(1);
    down = false;
    await api.revealTin(1);
    expect(seen(calls)).toEqual([
      "/device/challenge", "/customers/1/reveal-tin",
      "/device/challenge", "/device/prove", "/customers/1/reveal-tin",
    ]);
  });

  it("is not asked of a plain browser", async () => {
    const calls = routes();
    await api.revealTin(1);
    expect(seen(calls)).toEqual(["/customers/1/reveal-tin"]);
  });
});

describe("activating", () => {
  it("sends the computer's signature", async () => {
    fakeDeskApp(() => SIGNED);
    const calls = routes();
    await api.activateCheckDevice("Front");
    expect(calls.at(-1)?.body).toEqual({
      name: "Front", proof: { public_key: "PUB", signature: "SIG", challenge: "abc" },
    });
  });

  it("sends none when the computer has no key, for the server to refuse", async () => {
    fakeDeskApp(() => ({ ok: false }));
    const calls = routes({ [`POST ${BASE}/device/activate`]: { status: 409, body: { detail: "Open the app" } } });
    await expect(api.activateCheckDevice("Front")).rejects.toThrow("Open the app");
    expect(calls.at(-1)?.body).toEqual({ name: "Front" });
  });
});
