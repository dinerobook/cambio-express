import { useMemo, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  fetchPunchChallenge,
  useClockInMutation, useClockOutMutation,
  useStartBreakMutation, useStopBreakMutation,
  useTimeClockRoster, useTimeClockStatus,
  type PunchInput, type TimeClockEntryRow,
} from "../api/timeclock";
import { useStoreInfo } from "../api/account";
import { apiErrorMessage } from "../lib/api";
import { formatTimestamp } from "../lib/datetime";
import { getCurrentCoordinates } from "../lib/geolocation";
import { passkeysSupported, performPasskeyAssert } from "../lib/webauthn";
import {
  Button, Card, EmptyState, ErrorState, Field, InfoTip, Input,
  PageHeader, PageShell, PageSkeleton, SectionTitle, Select,
  Table, tdStyle, thStyle, useToast,
} from "../components/ui";
import styles from "./TimeClock.module.css";
import { PageCrumbs } from "../components/PageCrumbs";
import { NobodyOnPayroll } from "../components/NobodyOnPayroll";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// /app/timeclock — employee punch page. Pick your roster name,
// clock in / out; any number of people can be on the clock at once.
// Every case: api/Modules/TimeClock/SCENARIOS.md. The panel below
// reflects every open entry at the store so a cashier can see if
// their name is already punched (e.g. by a different terminal).

export default function TimeClock() {
  const queryClient   = useQueryClient();
  const roster        = useTimeClockRoster({ live: true });
  const status        = useTimeClockStatus();
  const { data: storeInfo } = useStoreInfo();
  const clockIn   = useClockInMutation();
  const clockOut  = useClockOutMutation();
  const startBrk  = useStartBreakMutation();
  const stopBrk   = useStopBreakMutation();

  const [picked, setPicked] = useState<{ id: number; shift: string } | null>(null);
  const [notes, setNotes]   = useState("");
  // From the first press to the answer, the passkey prompt and the
  // location included.
  const [busy, setBusy]     = useState<"clock" | "break" | null>(null);
  const toast = useToast();
  const t = useT();

  const openByEmp = useMemo(() => {
    const map = new Map<number, TimeClockEntryRow>();
    for (const r of status.data?.open_entries ?? []) {
      map.set(r.store_employee_id, r);
    }
    return map;
  }, [status.data]);

  // Off payroll nobody clocks in; somebody whose shift is open when it
  // is switched off stays until they clock out.
  const people = (roster.data?.employees ?? []).filter(
    (m) => m.payroll_enabled || openByEmp.has(m.id),
  );
  const shiftOf = (id: number) => {
    const open = openByEmp.get(id);
    return open ? `${open.id} ${open.break_started_at ?? ""}` : "";
  };
  // The name can leave the list while it is picked, and the shift can
  // change on another screen (or be recorded while the answer is lost).
  // The button would then turn into its opposite under the finger, so
  // the person picks their name again and sees where they stand. What
  // they wrote goes with them, never onto the next person's shift.
  if (picked && !(people.some((m) => m.id === picked.id)
                  && shiftOf(picked.id) === picked.shift)) {
    setPicked(null);
    setNotes("");
  }

  const pickedEntry    = picked ? openByEmp.get(picked.id) ?? null : null;
  const pickedIsOpen   = pickedEntry !== null;
  const pickedOnBreak  = pickedEntry?.break_started_at != null;

  /** The one path of all four buttons. The screen is shared, so a punch
   *  that is recorded lets go of the person: the next one picks their own
   *  name, and a double click has nobody left to clock out again. */
  async function punch(
    which: "clock" | "break",
    act: () => Promise<unknown>, done: string, failed: string,
  ) {
    setBusy(which);
    try {
      await act();
      toast({ message: done, tone: "success" });
      setPicked(null);
      setNotes("");
    } catch (err) {
      // The passkey and location prompts throw sentences of their own.
      const anyError = which === "clock";
      toast({ message: apiErrorMessage(err, failed, { anyError }), tone: "error" });
      // Refused may mean the list is old: payroll switched off on
      // another screen. The shifts are read again below.
      void roster.refetch();
    }
    setBusy(null);
    void queryClient.invalidateQueries({ queryKey: ["timeclock", "status"] });
  }

  // True when the store has flipped on the passkey gate.
  // Determines whether the punch flow runs the extra WebAuthn
  // round-trip before hitting clock-in / clock-out.
  const passkeyRequired =
    Boolean(storeInfo?.store?.timeclock_require_passkey);
  const geofenceRequired =
    Boolean(storeInfo?.store?.timeclock_require_geofence);

  const empId   = picked?.id ?? 0;
  const empName = people.find((m) => m.id === empId)?.name ?? "";

  async function clock() {
    // Optional WebAuthn pre-step. When the store requires a
    // passkey, fetch a challenge → run the OS prompt → echo
    // the assertion back on the punch call. Skipped entirely
    // when the toggle is off so the existing punch flow keeps
    // its zero-prompt UX.
    const body: PunchInput = { store_employee_id: empId, notes };
    if (passkeyRequired) {
      if (!passkeysSupported()) {
        throw new Error(t("clock.noWebauthn"));
      }
      const challenge = await fetchPunchChallenge(empId);
      body.assertion = await performPasskeyAssert(challenge.options_json);
      body.assert_token = challenge.assert_token;
    }
    if (geofenceRequired) {
      // Browser GPS prompt — throws GeolocationDeniedError if
      // the user blocks it; ``punch`` shows its message.
      const coords = await getCurrentCoordinates();
      body.geo_lat = coords.lat;
      body.geo_lng = coords.lng;
    }
    await (pickedIsOpen ? clockOut : clockIn).mutateAsync(body);
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!picked || busy) return;
    void punch(
      "clock",
      clock,
      t(pickedIsOpen ? "clock.clockedOut" : "clock.clockedIn", { name: empName }),
      t("clock.punchFailed"),
    );
  }

  function onBreak() {
    void punch(
      "break",
      () => (pickedOnBreak ? stopBrk : startBrk).mutateAsync({ store_employee_id: empId }),
      t(pickedOnBreak ? "clock.backFromBreak" : "clock.breakStarted", { name: empName }),
      t("clock.breakFailed"),
    );
  }

  if (roster.isError && !roster.data) {
    return (
      <PageShell maxWidth="56rem">
        <PageHeader title={navWord("Time clock")} />
        <ErrorState
          message={t("schedule.rosterFailed")}
          onRetry={() => { void roster.refetch(); }}
        />
      </PageShell>
    );
  }

  // Both, or a person on the clock would be offered "Clock in" first.
  if (roster.isLoading || status.isLoading) {
    return (
      <PageShell maxWidth="56rem">
        <PageHeader title={navWord("Time clock")} />
        <PageSkeleton header={false} />
      </PageShell>
    );
  }

  return (
    <PageShell maxWidth="56rem">

      <PageCrumbs />

      <PageHeader
        title={navWord("Time clock")}
        tip={t("clock.subtitle")}
      />

      {people.length === 0 && (
        <Card>
          <NobodyOnPayroll />
        </Card>
      )}

      {people.length > 0 && (
        <Card>
          <form onSubmit={onSubmit} className={styles.form}>
            <Field label={t("payroll.rosterName")}>
              <Select
                value={picked ? String(picked.id) : ""}
                onChange={(e) => {
                  const id = Number(e.target.value);
                  setPicked(id ? { id, shift: shiftOf(id) } : null);
                }}
                disabled={busy !== null}
                required
              >
                <option value="">{t("clock.pickName")}</option>
                {people.map((m) => {
                  const open = openByEmp.get(m.id);
                  return (
                    <option key={m.id} value={m.id}>
                      {m.name}{open ? (
                        open.break_started_at
                          ? `  ${t("clock.onBreak")}`
                          : `  ${t("clock.clockedInTag")}`
                      ) : ""}
                    </option>
                  );
                })}
              </Select>
            </Field>
            <Field
              label={<>{t("schedule.notesOptional")}<InfoTip text={t("clock.notesTip")} /></>}
            >
              <Input
                type="text" maxLength={500}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                disabled={busy !== null}
              />
            </Field>
            <div className={styles.actions}>
              {pickedIsOpen && (
                <Button
                  type="button"
                  tone="secondary"
                  busy={busy === "break"}
                  disabled={busy !== null}
                  onClick={onBreak}
                >
                  {pickedOnBreak ? t("clock.endBreak") : t("clock.startBreak")}
                </Button>
              )}
              <Button
                type="submit"
                tone={pickedIsOpen ? "secondary" : "primary"}
                busy={busy === "clock"}
                disabled={!picked || busy !== null}
              >
                {pickedIsOpen ? t("clock.clockOut") : t("clock.clockIn")}
              </Button>
            </div>
          </form>
        </Card>
      )}

      <Card>
        <SectionTitle>{t("clock.current")}</SectionTitle>
        {status.isError && (
          <ErrorState
            message={t("clock.currentFailed")}
            onRetry={() => { void status.refetch(); }}
          />
        )}
        {status.data && status.data.open_entries.length === 0 && (
          <EmptyState title={t("clock.nobody")} />
        )}
        {status.data && status.data.open_entries.length > 0 && (
          <Table>
            <thead>
              <tr>
                {[t("payroll.rosterName"), t("clock.clockedInCol"), t("payroll.notes")].map((h) => (
                  <th key={h} style={thStyle}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {status.data.open_entries.map((r) => (
                <tr key={r.id}>
                  <td style={tdStyle}>{r.employee_name}</td>
                  <td style={tdStyle}>
                    <span className={styles.mono}>
                      {formatTimestamp(r.clock_in_at)}
                    </span>
                  </td>
                  <td style={tdStyle}>{r.notes || "—"}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </PageShell>
  );
}
