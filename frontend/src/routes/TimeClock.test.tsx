import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import TimeClock from "./TimeClock";
import { callsTo, mockFetch, type MockHandler } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// The punch page. Every shift's hours start here, so a punch that
// silently fails (or looks recorded when it was refused) is lost
// pay. Pinned: the roster + open shifts render, the button follows
// the picked person's state, a refused punch shows the server's
// reason, and a failed load offers a retry.

const webauthn = vi.hoisted(() => ({ supported: true, assert: vi.fn() }));
vi.mock("../lib/webauthn", () => ({
  passkeysSupported: () => webauthn.supported,
  performPasskeyAssert: (...a: unknown[]) => webauthn.assert(...a),
  performPasskeyRegister: vi.fn(),
}));

const ROSTER = { employees: [
  { id: 3, name: "Ana", payroll_enabled: true },
  { id: 4, name: "Beto", payroll_enabled: true },
] };
const OPEN_ANA = {
  id: 41, store_employee_id: 3, employee_name: "Ana",
  clock_in_at: "2026-10-09T15:00:00", clock_out_at: null, hours_worked: null,
  notes: "covering", status: "pending", adjusted: false,
  break_started_at: null, break_minutes: 0, late_minutes: null,
};
const STORE = { store: { timeclock_require_passkey: false, timeclock_require_geofence: false } };

function routes(extra: Record<string, MockHandler> = {}): Record<string, MockHandler> {
  return {
    "GET /api/v2/timeclock/roster": { body: ROSTER },
    "GET /api/v2/timeclock/status": { body: { open_entries: [OPEN_ANA] } },
    "GET /api/v2/admin/store-info": { body: STORE },
    ...extra,
  };
}

afterEach(() => { vi.unstubAllGlobals(); });

async function pick(name: string) {
  const select = await screen.findByRole("combobox", { name: /Roster name/ });
  const option = screen.getAllByRole("option").find((o) => o.textContent?.startsWith(name));
  await userEvent.selectOptions(select, option!);
}

describe("Time clock punch page", () => {
  it("lists the roster and who is on the clock", async () => {
    mockFetch(routes());
    renderRoute(<TimeClock />);
    expect(await screen.findByRole("option", { name: /Ana\s+\(clocked in\)/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Beto" })).toBeInTheDocument();
    expect(await screen.findByText("covering")).toBeInTheDocument();
  });

  it("shows the empty state when nobody is clocked in", async () => {
    mockFetch(routes({ "GET /api/v2/timeclock/status": { body: { open_entries: [] } } }));
    renderRoute(<TimeClock />);
    expect(await screen.findByText("Nobody's on the clock right now.")).toBeInTheDocument();
  });

  it("clocks a person in and says so", async () => {
    const calls = mockFetch(routes({
      "POST /api/v2/timeclock/clock-in": { body: { entry: { ...OPEN_ANA, id: 42, store_employee_id: 4 } } },
    }));
    renderRoute(<TimeClock />);
    await pick("Beto");
    expect(screen.queryByRole("button", { name: "Start break" })).not.toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox"), "early");
    await userEvent.click(screen.getByRole("button", { name: "Clock in" }));
    expect(await screen.findByText("Beto clocked in.")).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/timeclock/clock-in")[0].body).toEqual({
      store_employee_id: 4, notes: "early",
    });
  });

  it("offers Clock out and a break for someone already on the clock", async () => {
    const calls = mockFetch(routes({
      "POST /api/v2/timeclock/clock-out": { body: { entry: OPEN_ANA } },
      "POST /api/v2/timeclock/break/start": { body: { entry: OPEN_ANA } },
    }));
    renderRoute(<TimeClock />);
    await pick("Ana");
    await userEvent.click(screen.getByRole("button", { name: "Start break" }));
    expect(await screen.findByText("Ana started a break.")).toBeInTheDocument();
    await pick("Ana");
    await userEvent.click(screen.getByRole("button", { name: "Clock out" }));
    expect(await screen.findByText("Ana clocked out.")).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/timeclock/clock-in")).toHaveLength(0);
    expect(callsTo(calls, "POST /api/v2/timeclock/clock-out")[0].body)
      .toMatchObject({ store_employee_id: 3 });
  });

  it("shows the server's reason when a punch is refused", async () => {
    mockFetch(routes({
      "POST /api/v2/timeclock/clock-in": {
        status: 422, body: { detail: "Outside business hours." },
      },
    }));
    renderRoute(<TimeClock />);
    await pick("Beto");
    await userEvent.click(screen.getByRole("button", { name: "Clock in" }));
    expect(await screen.findByText("Outside business hours.")).toBeInTheDocument();
    expect(screen.queryByText("Beto clocked in.")).not.toBeInTheDocument();
  });

  it("shows a refused (403) break change", async () => {
    mockFetch(routes({
      "POST /api/v2/timeclock/break/start": { status: 403, body: { detail: "Not your shift." } },
    }));
    renderRoute(<TimeClock />);
    await pick("Ana");
    await userEvent.click(screen.getByRole("button", { name: "Start break" }));
    expect(await screen.findByText("Not your shift.")).toBeInTheDocument();
  });

  it("runs the passkey prompt first when the store requires one", async () => {
    webauthn.supported = true;
    webauthn.assert.mockReset().mockResolvedValue({ id: "a1" });
    const calls = mockFetch(routes({
      "GET /api/v2/admin/store-info": { body: { store: { timeclock_require_passkey: true } } },
      "POST /api/v2/timeclock/passkey/challenge": {
        body: { options_json: "{}", assert_token: "assert-4" },
      },
      "POST /api/v2/timeclock/clock-in": { body: { entry: OPEN_ANA } },
    }));
    renderRoute(<TimeClock />);
    await pick("Beto");
    await waitFor(() => expect(callsTo(calls, "GET /api/v2/admin/store-info")).toHaveLength(1));
    await userEvent.click(screen.getByRole("button", { name: "Clock in" }));
    expect(await screen.findByText("Beto clocked in.")).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/timeclock/clock-in")[0].body).toEqual({
      store_employee_id: 4, notes: "", assert_token: "assert-4", assertion: { id: "a1" },
    });
  });

  it("refuses to punch without WebAuthn when the store requires a passkey", async () => {
    webauthn.supported = false;
    const calls = mockFetch(routes({
      "GET /api/v2/admin/store-info": { body: { store: { timeclock_require_passkey: true } } },
    }));
    renderRoute(<TimeClock />);
    await pick("Beto");
    await waitFor(() => expect(callsTo(calls, "GET /api/v2/admin/store-info")).toHaveLength(1));
    await userEvent.click(screen.getByRole("button", { name: "Clock in" }));
    expect(await screen.findByText(/requires a passkey for time-clock punches/)).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/timeclock/clock-in")).toHaveLength(0);
  });

  it("offers a retry when the roster fails to load", async () => {
    let fail = true;
    mockFetch(routes({
      "GET /api/v2/timeclock/roster": () => (fail
        ? { status: 500, body: { detail: "boom" } }
        : { body: ROSTER }),
    }));
    renderRoute(<TimeClock />);
    expect(await screen.findByText("Couldn't load the store roster.")).toBeInTheDocument();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.getByRole("option", { name: "Beto" })).toBeInTheDocument());
  });

  it("offers a retry when the open shifts fail to load", async () => {
    mockFetch(routes({ "GET /api/v2/timeclock/status": { status: 500, body: {} } }));
    renderRoute(<TimeClock />);
    expect(await screen.findByText("Couldn't load current shifts.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});

// Owner, 2026-12-28: a person whose payroll is off is not on the Time
// clock either, but a shift that is open is never left open.
describe("Who the Time clock lists", () => {
  const names = () => screen.getAllByRole("option").slice(1)
    .map((o) => o.textContent?.split("  ")[0]);
  const person = (id: number, name: string, on: boolean) => (
    { id, name, payroll_enabled: on });
  const nobodyIn = { body: { open_entries: [] } };

  it("offers only people with payroll on", async () => {
    mockFetch(routes({
      "GET /api/v2/timeclock/roster": { body: { employees: [
        person(9, "Boss", false), person(4, "Beto", true),
      ] } },
      "GET /api/v2/timeclock/status": nobodyIn,
    }));
    renderRoute(<TimeClock />);
    expect(await screen.findByRole("option", { name: "Beto" })).toBeInTheDocument();
    expect(names()).toEqual(["Beto"]);
  });

  it("keeps a person who is clocked in until they clock out", async () => {
    let open = [OPEN_ANA];
    const calls = mockFetch(routes({
      "GET /api/v2/timeclock/roster": { body: { employees: [
        person(3, "Ana", false), person(4, "Beto", true),
      ] } },
      "GET /api/v2/timeclock/status": () => ({ body: { open_entries: open } }),
      "POST /api/v2/timeclock/clock-out": () => {
        open = [];
        return { body: { entry: OPEN_ANA } };
      },
    }));
    renderRoute(<TimeClock />);
    await screen.findByRole("option", { name: /Ana\s+\(clocked in\)/ });
    await pick("Ana");
    await userEvent.click(screen.getByRole("button", { name: "Clock out" }));
    await waitFor(() => expect(names()).toEqual(["Beto"]));
    expect(callsTo(calls, "POST /api/v2/timeclock/clock-out")).toHaveLength(1);
    // Nobody is picked by now, so no button acts on Ana.
    expect(screen.getByRole("combobox", { name: /Roster name/ })).toHaveValue("");
    expect(screen.getByRole("button", { name: "Clock in" })).toBeDisabled();
  });

  it("reads the people again when a punch is refused", async () => {
    let on = true;
    mockFetch(routes({
      "GET /api/v2/timeclock/roster": () => ({ body: { employees: [
        person(3, "Ana", true), person(4, "Beto", on),
      ] } }),
      "GET /api/v2/timeclock/status": nobodyIn,
      "POST /api/v2/timeclock/clock-in": () => {
        on = false;
        return { status: 409, body: { detail:
          "Payroll is off for Beto. Switch it on in Edit employee, on the Payroll tab." } };
      },
    }));
    renderRoute(<TimeClock />);
    await pick("Beto");
    await userEvent.click(screen.getByRole("button", { name: "Clock in" }));
    expect(await screen.findByText(/Payroll is off for Beto/)).toBeInTheDocument();
    await waitFor(() => expect(names()).toEqual(["Ana"]));
  });

  it("says where to switch payroll on when nobody has it", async () => {
    mockFetch(routes({
      "GET /api/v2/timeclock/roster": { body: { employees: [person(9, "Boss", false)] } },
      "GET /api/v2/timeclock/status": nobodyIn,
    }));
    renderRoute(<TimeClock />);
    expect(await screen.findByText("Nobody is on payroll yet")).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByRole("link", { name: "Open Employees" }))
      .toHaveAttribute("href", "/employees");
  });
});

describe("A Time clock that stands open on the counter", () => {
  const ana = { id: 3, name: "Ana", payroll_enabled: true };
  afterEach(() => { vi.useRealTimers(); });

  it("shows a person by itself once their payroll is switched on", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let on = false;
    mockFetch(routes({
      "GET /api/v2/timeclock/roster": () => ({ body: { employees: [
        { ...ana, payroll_enabled: on },
      ] } }),
      "GET /api/v2/timeclock/status": { body: { open_entries: [] } },
    }));
    renderRoute(<TimeClock />);
    expect(await screen.findByText("Nobody is on payroll yet")).toBeInTheDocument();
    on = true;
    await act(() => vi.advanceTimersByTimeAsync(61_000));
    expect(await screen.findByRole("option", { name: "Ana" })).toBeInTheDocument();
    expect(screen.queryByText("Nobody is on payroll yet")).toBeNull();
  });

  it("keeps the form when the people cannot be read again", async () => {
    let down = false;
    const calls = mockFetch(routes({
      "GET /api/v2/timeclock/roster": () => (down
        ? { status: 503, body: {} } : { body: ROSTER }),
      "POST /api/v2/timeclock/clock-out": () => {
        down = true;
        return { status: 503, body: {} };
      },
    }));
    renderRoute(<TimeClock />);
    await screen.findByRole("option", { name: /Ana\s+\(clocked in\)/ });
    await pick("Ana");
    await userEvent.click(screen.getByRole("button", { name: "Clock out" }));
    await waitFor(() => expect(
      callsTo(calls, "GET /api/v2/timeclock/roster")).toHaveLength(2));
    expect(await screen.findByRole("button", { name: "Clock out" })).toBeEnabled();
    expect(screen.queryByText("Couldn't load the store roster.")).toBeNull();
  });

  it("does not send somebody to Employees who cannot change a person", async () => {
    signInAs({ role: "employee", without: ["users.update"] });
    mockFetch(routes({
      "GET /api/v2/timeclock/roster": { body: { employees: [
        { ...ana, payroll_enabled: false },
      ] } },
      "GET /api/v2/timeclock/status": { body: { open_entries: [] } },
    }));
    renderRoute(<TimeClock />);
    expect(await screen.findByText("Nobody is on payroll yet")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open Employees" })).toBeNull();
  });
});

// Owner, 2026-12-29: the screen on the counter is everybody's. A name
// that stayed picked clocked that person out when the next one, or the
// second press of a double click, hit the button.
describe("One screen, many people", () => {
  type Shift = typeof OPEN_ANA | (Omit<typeof OPEN_ANA, "break_started_at">
    & { break_started_at: string });
  const NAMES: Record<number, string> = { 3: "Ana", 4: "Beto" };

  /** A server that keeps the shifts, so the page sees what a punch did. */
  function clockServer(start: Shift[] = [], extra: Record<string, MockHandler> = {}) {
    const state = { open: start, nextId: 50 };
    const id = (req: { body: unknown }) =>
      (req.body as { store_employee_id: number }).store_employee_id;
    const punchIn = (who: number) => {
      state.nextId += 1;
      state.open = [...state.open, {
        ...OPEN_ANA, id: state.nextId, store_employee_id: who, employee_name: NAMES[who],
      }];
    };
    const onBreak = (who: number, at: string | null) => {
      state.open = state.open.map((s) => (
        s.store_employee_id === who ? { ...s, break_started_at: at } as Shift : s));
    };
    const calls = mockFetch({
      ...routes(),
      "GET /api/v2/timeclock/status": () => ({ body: { open_entries: state.open } }),
      "POST /api/v2/timeclock/clock-in": (req) => {
        punchIn(id(req));
        return { status: 201, body: { entry: OPEN_ANA } };
      },
      "POST /api/v2/timeclock/clock-out": (req) => {
        state.open = state.open.filter((s) => s.store_employee_id !== id(req));
        return { body: { entry: OPEN_ANA } };
      },
      "POST /api/v2/timeclock/break/start": (req) => {
        onBreak(id(req), "2026-10-09T18:00:00");
        return { body: { entry: OPEN_ANA } };
      },
      "POST /api/v2/timeclock/break/stop": (req) => {
        onBreak(id(req), null);
        return { body: { entry: OPEN_ANA } };
      },
      ...extra,
    });
    const punches = () => calls.filter((c) => c.method === "POST")
      .map((c) => `${c.path.replace("/api/v2/timeclock/", "")} ${NAMES[id(c)]}`);
    return { calls, state, punchIn, punches };
  }
  const names = () => screen.getByRole("combobox", { name: /Roster name/ });
  const button = (name: string) => screen.getByRole("button", { name });
  const ON_BREAK = { ...OPEN_ANA, break_started_at: "2026-10-09T18:00:00" };

  it("lets the next person clock in while the first is still on the clock", async () => {
    const { punches } = clockServer();
    renderRoute(<TimeClock />);
    await pick("Ana");
    await userEvent.click(button("Clock in"));
    expect(await screen.findByText("Ana clocked in.")).toBeInTheDocument();
    await pick("Beto");
    await userEvent.click(button("Clock in"));
    expect(await screen.findByText("Beto clocked in.")).toBeInTheDocument();
    expect(punches()).toEqual(["clock-in Ana", "clock-in Beto"]);
    await waitFor(() => expect(
      screen.getAllByRole("cell", { name: /^(Ana|Beto)$/ }).map((c) => c.textContent),
    ).toEqual(["Ana", "Beto"]));
  });

  describe.each([
    ["Clock in", [], "Ana clocked in.", "clock-in Ana"],
    ["Clock out", [OPEN_ANA], "Ana clocked out.", "clock-out Ana"],
    ["Start break", [OPEN_ANA], "Ana started a break.", "break/start Ana"],
    ["End break", [ON_BREAK], "Ana is back from break.", "break/stop Ana"],
  ] as [string, Shift[], string, string][])("%s", (label, open, said, sent) => {
    async function ready() {
      const server = clockServer(open);
      renderRoute(<TimeClock />);
      if (open.length) await screen.findByRole("option", { name: /Ana\s+\(/ });
      await pick("Ana");
      await userEvent.type(screen.getByRole("textbox"), "covering for Beto");
      return server;
    }

    it("lets go of the name and the note once it is recorded", async () => {
      const { punches } = await ready();
      await userEvent.click(button(label));
      expect(await screen.findByText(said)).toBeInTheDocument();
      expect(punches()).toEqual([sent]);
      expect(names()).toHaveValue("");
      expect(screen.getByRole("textbox")).toHaveValue("");
      expect(button("Clock in")).toBeDisabled();
      expect(screen.queryByRole("button", { name: /break/ })).toBeNull();
    });

    it("does one thing for a double click", async () => {
      const { punches } = await ready();
      const place = button(label);
      await userEvent.click(place);
      expect(await screen.findByText(said)).toBeInTheDocument();
      // The second press lands where the first did, once the screen has
      // read the shifts again.
      await waitFor(() => expect(
        screen.queryByRole("option", { name: open.length ? /Ana$/ : /Ana\s+\(clocked in\)/ })
        ?? screen.queryByRole("option", { name: /Ana\s+\(/ })).not.toBeNull());
      await userEvent.click(place);
      await userEvent.click(screen.getAllByRole("button", { name: /^Clock/ })[0]);
      expect(punches()).toEqual([sent]);
    });
  });

  it("takes one press while the passkey prompt is open", async () => {
    webauthn.supported = true;
    let answer: (v: unknown) => void = () => {};
    webauthn.assert.mockReset().mockReturnValue(new Promise((r) => { answer = r; }));
    const { calls } = clockServer([OPEN_ANA], {
      "GET /api/v2/admin/store-info": { body: { store: { timeclock_require_passkey: true } } },
      "POST /api/v2/timeclock/passkey/challenge": {
        body: { options_json: "{}", assert_token: "assert-3" },
      },
    });
    renderRoute(<TimeClock />);
    await screen.findByRole("option", { name: /Ana\s+\(clocked in\)/ });
    await pick("Ana");
    await waitFor(() => expect(callsTo(calls, "GET /api/v2/admin/store-info")).toHaveLength(1));
    const press = button("Clock out");
    await userEvent.click(press);
    await waitFor(() => expect(webauthn.assert).toHaveBeenCalledTimes(1));
    await userEvent.click(press);
    expect(names()).toBeDisabled();
    expect(screen.getByRole("textbox")).toBeDisabled();
    expect(button("Start break")).toBeDisabled();
    answer({ id: "a1" });
    expect(await screen.findByText("Ana clocked out.")).toBeInTheDocument();
    expect(webauthn.assert).toHaveBeenCalledTimes(1);
    expect(callsTo(calls, "POST /api/v2/timeclock/clock-out")).toHaveLength(1);
    expect(names()).toBeEnabled();
  });

  it("keeps the name and the note when nothing was recorded", async () => {
    clockServer([], {
      "POST /api/v2/timeclock/clock-in": {
        status: 403, body: { detail: "Too far from the store." },
      },
    });
    renderRoute(<TimeClock />);
    await pick("Beto");
    await userEvent.type(screen.getByRole("textbox"), "early");
    await userEvent.click(button("Clock in"));
    expect(await screen.findByText("Too far from the store.")).toBeInTheDocument();
    expect(names()).toHaveValue("4");
    expect(screen.getByRole("textbox")).toHaveValue("early");
    expect(button("Clock in")).toBeEnabled();
  });

  it("does not clock out a person whose clock in was recorded but not answered", async () => {
    const server: ReturnType<typeof clockServer> = clockServer([], {
      "POST /api/v2/timeclock/clock-in": () => {
        server.punchIn(3);
        return { status: 503, body: {} };
      },
    });
    renderRoute(<TimeClock />);
    await pick("Ana");
    await userEvent.type(screen.getByRole("textbox"), "back at 5");
    const press = button("Clock in");
    await userEvent.click(press);
    expect(await screen.findByRole("option", { name: /Ana\s+\(clocked in\)/ })).toBeInTheDocument();
    await userEvent.click(press);
    expect(server.punches()).toEqual(["clock-in Ana"]);
    expect(names()).toHaveValue("");
    // Nor does the next person's shift carry her note.
    expect(screen.getByRole("textbox")).toHaveValue("");
  });

  it("does not end a break that was started but not answered", async () => {
    const server: ReturnType<typeof clockServer> = clockServer([OPEN_ANA], {
      "POST /api/v2/timeclock/break/start": () => {
        server.state.open = [ON_BREAK];
        return { status: 503, body: {} };
      },
    });
    renderRoute(<TimeClock />);
    await pick("Ana");
    const press = button("Start break");
    await userEvent.click(press);
    expect(await screen.findByRole("option", { name: /Ana\s+\(on break\)/ })).toBeInTheDocument();
    await userEvent.click(press);
    expect(server.punches()).toEqual(["break/start Ana"]);
    expect(names()).toHaveValue("");
  });

  it("lets go of the name when the shifts cannot be read again", async () => {
    let down = false;
    const { punches } = clockServer([], {
      "GET /api/v2/timeclock/status": () => (down
        ? { status: 503, body: {} } : { body: { open_entries: [] } }),
      "POST /api/v2/timeclock/clock-in": () => {
        down = true;
        return { status: 201, body: { entry: OPEN_ANA } };
      },
    });
    renderRoute(<TimeClock />);
    await pick("Ana");
    const press = button("Clock in");
    await userEvent.click(press);
    expect(await screen.findByText("Ana clocked in.")).toBeInTheDocument();
    await userEvent.click(press);
    expect(punches()).toEqual(["clock-in Ana"]);
    expect(names()).toHaveValue("");
  });

  it("waits for the shifts before a name can be picked", async () => {
    clockServer([OPEN_ANA]);
    const answer = globalThis.fetch;
    let go: () => void = () => {};
    const slow = new Promise<void>((r) => { go = r; });
    vi.stubGlobal("fetch", vi.fn(async (...a: Parameters<typeof fetch>) => {
      if (String(a[0]).includes("/timeclock/status")) await slow;
      return answer(...a);
    }));
    renderRoute(<TimeClock />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalledWith(
      expect.stringContaining("/timeclock/roster"), expect.anything()));
    await act(() => new Promise((r) => { setTimeout(r, 50); }));
    expect(screen.queryByRole("combobox")).toBeNull();
    go();
    await pick("Ana");
    expect(button("Clock out")).toBeEnabled();
  });

  it("stops waiting for a location nobody answers", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const place: { found?: PositionCallback } = {};
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator) as Navigator, {
      geolocation: { getCurrentPosition: (ok: PositionCallback) => { place.found = ok; } },
    }));
    try {
      const { calls, punches } = clockServer([], {
        "GET /api/v2/admin/store-info": { body: { store: { timeclock_require_geofence: true } } },
      });
      renderRoute(<TimeClock />);
      await pick("Ana");
      await waitFor(() => expect(callsTo(calls, "GET /api/v2/admin/store-info")).toHaveLength(1));
      await act(() => vi.advanceTimersByTimeAsync(50));
      await userEvent.click(button("Clock in"));
      expect(names()).toBeDisabled();
      await act(() => vi.advanceTimersByTimeAsync(46_000));
      expect(await screen.findByText(/question about your location was not answered/)).toBeInTheDocument();
      expect(names()).toBeEnabled();
      expect(names()).toHaveValue("3");
      // Answered after all: too late, nobody is clocked in behind their back.
      place.found?.({ coords: { latitude: 1, longitude: 2, accuracy: 5 } } as GeolocationPosition);
      await act(() => vi.advanceTimersByTimeAsync(100));
      expect(punches()).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("lets go of a person whose shift changed on another screen", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const server = clockServer();
      renderRoute(<TimeClock />);
      await pick("Ana");
      await userEvent.type(screen.getByRole("textbox"), "back at 5");
      server.punchIn(3);
      await act(() => vi.advanceTimersByTimeAsync(21_000));
      expect(await screen.findByRole("option", { name: /Ana\s+\(clocked in\)/ })).toBeInTheDocument();
      expect(names()).toHaveValue("");
      expect(screen.getByRole("textbox")).toHaveValue("");
      expect(button("Clock in")).toBeDisabled();
      // And it does not come back by itself when the shift is over.
      server.state.open = [];
      await act(() => vi.advanceTimersByTimeAsync(21_000));
      expect(await screen.findByRole("option", { name: "Ana" })).toBeInTheDocument();
      expect(names()).toHaveValue("");
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("Time clock punch page in Spanish", () => {
  it("says in Spanish that the person is already on the clock", async () => {
    setLanguage("es");
    let open: (typeof OPEN_ANA)[] = [];
    mockFetch(routes({
      "GET /api/v2/timeclock/status": () => ({ body: { open_entries: open } }),
      "POST /api/v2/timeclock/clock-in": () => {
        open = [OPEN_ANA];
        return { status: 409, body: { detail: "Ana is already clocked in." } };
      },
    }));
    renderRoute(<TimeClock />);
    const select = await screen.findByRole("combobox", { name: /Nombre en la lista/ });
    await userEvent.selectOptions(select, "3");
    await userEvent.click(screen.getByRole("button", { name: "Marcar entrada" }));
    expect(await screen.findByText("Ana ya marcó su entrada.")).toBeInTheDocument();
    await waitFor(() => expect(select).toHaveValue(""));
  });

  it("shows the roster, tags and buttons in Spanish and punches", async () => {
    setLanguage("es");
    const calls = mockFetch(routes({
      "POST /api/v2/timeclock/clock-in": { body: { entry: { ...OPEN_ANA, id: 42, store_employee_id: 4 } } },
    }));
    renderRoute(<TimeClock />);
    expect(await screen.findByRole("option", { name: /Ana\s+\(en turno\)/ })).toBeInTheDocument();
    expect(await screen.findByText("En turno ahora")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["clock.", "payroll.", "schedule.", "common."])).toEqual([]);
    const select = screen.getByRole("combobox", { name: /Nombre en la lista/ });
    await userEvent.selectOptions(select, "4");
    await userEvent.click(screen.getByRole("button", { name: "Marcar entrada" }));
    expect(await screen.findByText("Beto marcó su entrada.")).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/timeclock/clock-in")).toHaveLength(1);
  });
});
