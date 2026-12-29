import { useMemo, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  createShift,
  deleteShift,
  updateShift,
  onPayroll, useShifts, useTimeClockRoster,
  type ShiftRow,
} from "../api/timeclock";
import { apiErrorMessage } from "../lib/api";
import {
  Alert, Button, Card, ConfirmDialog, ErrorState, Field,
  Input, Loading, Modal, ModalActions, PageHeader, PageShell, PageSkeleton,
  PeriodStepper, Select, useToast,
} from "../components/ui";
import styles from "./AdminTimeClockSchedule.module.css";
import {
  addDaysIso, formatDayLabel, formatWeekRange, mondayOfIso, todayIso,
  weekdayNamesShort, weekdayOfIso,
} from "../lib/datetime";
import { NobodyOnPayroll } from "../components/NobodyOnPayroll";
import { PageCrumbs } from "../components/PageCrumbs";
import { useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// /app/admin/timeclock/schedule — admin shift planner.
//
// v1 layout: a 7-day grid for the picked week, one column per
// day, one card per scheduled shift inside the column.  "Add shift"
// in a day and "Edit" on a shift open the same popup: a day's column
// is too narrow for a form (its Start and End were cut off).
// Punches (TimeClockEntry) are tracked separately — this page
// is the operator's PLAN, not the actual punches.  Late-arrival
// / no-show derivation against actual punches is a follow-up.

export default function AdminTimeClockSchedule() {
  const queryClient = useQueryClient();
  const roster      = useTimeClockRoster();
  // The week's Monday as YYYY-MM-DD; weekEnd is the exclusive end
  // (the next Monday), as the shifts API takes it.
  const [weekStart, setWeekStart] = useState(() => mondayOfIso(todayIso()));
  const weekEnd     = addDaysIso(weekStart, 7);
  const shifts      = useShifts(weekStart, weekEnd);
  // The popup lives on the page, not in its day: a refused save reads
  // the people again, and the popup keeps saying why whatever that
  // changes behind it.
  const [form, setForm] = useState<ShiftDraft | null>(null);
  const toast = useToast();
  const t = useT();

  function saved(message: string) {
    toast({ message, tone: "success" });
    queryClient.invalidateQueries({ queryKey: ["timeclock", "shifts"] });
  }

  const shiftsByDay = useMemo(() => {
    const map = new Map<string, ShiftRow[]>();
    for (const s of shifts.data?.rows ?? []) {
      const list = map.get(s.shift_date) ?? [];
      list.push(s);
      map.set(s.shift_date, list);
    }
    return map;
  }, [shifts.data]);

  if (roster.isError && !roster.data) {
    return (
      <PageShell>
        <PageHeader title={navWord("Schedule")} />
        <ErrorState
          message={t("schedule.rosterFailed")}
          onRetry={() => { void roster.refetch(); }}
        />
      </PageShell>
    );
  }
  if (roster.isLoading) {
    return (
      <PageShell>
        <PageHeader title={navWord("Schedule")} />
        <PageSkeleton header={false} />
      </PageShell>
    );
  }
  const people = onPayroll(roster.data?.employees ?? []);

  return (
    <PageShell>

      <PageCrumbs />

      <PageHeader
        title={navWord("Schedule")}
        tip={t("schedule.subtitle")}
      />

      <Card>
        <PeriodStepper
          unit="week"
          variant="labeled"
          fill
          onPrev={() => setWeekStart(addDaysIso(weekStart, -7))}
          onNext={() => setWeekStart(addDaysIso(weekStart, 7))}
          onToday={() => setWeekStart(mondayOfIso(todayIso()))}
          todayLabel={t("schedule.thisWeek")}
        >
          <div className={styles.weekLabel}>
            {formatWeekRange(weekStart)}
          </div>
        </PeriodStepper>
      </Card>

      {people.length === 0 && (
        <Card>
          <NobodyOnPayroll />
        </Card>
      )}

      {shifts.isLoading ? (
        <Card><Loading /></Card>
      ) : shifts.isError && !shifts.data ? (
        // A failed load is not an empty week: an empty grid would
        // invite the admin to re-plan shifts that already exist.
        <ErrorState
          message={t("schedule.loadFailed")}
          onRetry={() => { void shifts.refetch(); }}
          busy={shifts.isFetching}
        />
      ) : (people.length > 0 || shiftsByDay.size > 0) && (
        <div className={styles.weekGrid}>
          {Array.from({ length: 7 }, (_, i) => {
            const iso = addDaysIso(weekStart, i);
            return (
              <DayColumn
                key={iso}
                date={iso}
                shifts={shiftsByDay.get(iso) ?? []}
                canAdd={people.length > 0}
                onAdd={() => setForm({ date: iso })}
                onEdit={(shift) => setForm({ date: iso, existing: shift })}
                onDeleted={saved}
                onError={(message) => toast({ message, tone: "error" })}
              />
            );
          })}
        </div>
      )}

      {form && (
        <ShiftModal
          date={form.date}
          existing={form.existing}
          people={people}
          onClose={() => setForm(null)}
          onSaved={(message) => { setForm(null); saved(message); }}
          // Refused may mean payroll was switched off meanwhile.
          onRefused={() => { void roster.refetch(); }}
        />
      )}
    </PageShell>
  );
}


interface Person { id: number; name: string }

/** What the popup is open for: a new shift on a day, or one of its. */
interface ShiftDraft { date: string; existing?: ShiftRow }

function DayColumn({
  date, shifts, canAdd, onAdd, onEdit, onDeleted, onError,
}: {
  /** YYYY-MM-DD. */
  date: string;
  shifts: ShiftRow[];
  /** Somebody is on payroll. */
  canAdd: boolean;
  onAdd: () => void;
  onEdit: (shift: ShiftRow) => void;
  onDeleted: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const t = useT();
  const isToday = date === todayIso();
  return (
    <div className={`${styles.dayCol}${isToday ? " " + styles.dayColToday : ""}`}>
      <div className={styles.dayHeader}>
        <span className={styles.dayName}>
          {weekdayNamesShort()[weekdayOfIso(date)]}
        </span>
        <span className={styles.dayDate}>{Number(date.slice(8, 10))}</span>
      </div>
      <div className={styles.dayBody}>
        {shifts.length === 0 && (
          <div className={styles.empty}>{t("schedule.noShifts")}</div>
        )}
        {shifts.map((s) => (
          <ShiftCard
            key={s.id} shift={s} onEdit={() => onEdit(s)}
            onDeleted={onDeleted} onError={onError}
          />
        ))}
        {canAdd && (
          <Button type="button" tone="secondary" onClick={onAdd}>
            {t("schedule.addShift")}
          </Button>
        )}
      </div>
    </div>
  );
}


function ShiftCard({
  shift, onEdit, onDeleted, onError,
}: {
  shift: ShiftRow;
  onEdit: () => void;
  onDeleted: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const t = useT();

  async function doDelete() {
    setBusy(true);
    try {
      await deleteShift(shift.id);
      onDeleted(t("schedule.deleted", { name: shift.employee_name }));
      setConfirmingDelete(false);
    } catch (err) {
      onError(apiErrorMessage(err, t("schedule.deleteFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={styles.shift}>
      <div className={styles.shiftTimes}>
        {trimSeconds(shift.start_time)}–{trimSeconds(shift.end_time)}
      </div>
      <div className={styles.shiftWho}>{shift.employee_name}</div>
      {shift.notes && (
        <div className={styles.shiftNotes}>{shift.notes}</div>
      )}
      <div className={styles.shiftActions}>
        <button
          type="button" className={styles.linkBtn}
          onClick={onEdit}
        >
          {t("common.edit")}
        </button>
        <button
          type="button" className={styles.linkBtn}
          onClick={() => setConfirmingDelete(true)}
          disabled={busy}
        >
          {busy ? "…" : t("payroll.delete")}
        </button>
      </div>
      <ConfirmDialog
        open={confirmingDelete}
        title={t("schedule.deleteTitle")}
        message={t("schedule.deleteBody", {
          time: trimSeconds(shift.start_time), name: shift.employee_name,
        })}
        confirmLabel={t("payroll.delete")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { void doDelete(); }}
        onCancel={() => setConfirmingDelete(false)}
      />
    </div>
  );
}


/** Add or edit one planned shift. The page mounts it only while open,
 *  so each open starts fresh. */
function ShiftModal({
  date, existing, people, onClose, onSaved, onRefused,
}: {
  /** The day it is on, YYYY-MM-DD. */
  date: string;
  /** The shift to change; none = a new one. */
  existing?: ShiftRow;
  people: Person[];
  onClose: () => void;
  onSaved: (msg: string) => void;
  onRefused: () => void;
}) {
  const [empId, setEmpId] = useState<number | "">(
    existing?.store_employee_id ?? "",
  );
  const [startTime, setStartTime] = useState(
    existing ? trimSeconds(existing.start_time) : "09:00",
  );
  const [endTime, setEndTime] = useState(
    existing ? trimSeconds(existing.end_time) : "17:00",
  );
  // A planned shift keeps its person, on payroll by now or not.
  const choices = !existing || people.some((m) => m.id === existing.store_employee_id)
    ? people
    : [{ id: existing.store_employee_id, name: existing.employee_name }, ...people];
  const [notes, setNotes] = useState(existing?.notes ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const t = useT();

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (empId === "") return;
    setBusy(true);
    setError(null);
    const body = {
      store_employee_id: Number(empId),
      shift_date: date,
      start_time: startTime,
      end_time:   endTime,
      notes,
    };
    try {
      if (existing) {
        const updated = await updateShift(existing.id, body);
        onSaved(t("schedule.updated", { name: updated.employee_name }));
      } else {
        const created = await createShift(body);
        onSaved(t("schedule.scheduled", { name: created.employee_name }));
      }
    } catch (err) {
      setError(apiErrorMessage(err, t("schedule.saveFailed")));
      onRefused();
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={t(existing ? "schedule.editTitle" : "schedule.addTitle")}
      disabled={busy}
    >
      <form onSubmit={onSubmit} className="ds-form">
        <div className={styles.formDay}>{formatDayLabel(date)}</div>
        {error && <Alert tone="error">{error}</Alert>}
        <Field label={t("schedule.cashier")} required>
          <Select
            value={empId === "" ? "" : String(empId)}
            onChange={(e) => {
              const v = e.target.value;
              setEmpId(v === "" ? "" : Number(v));
            }}
            required
          >
            <option value="">{t("schedule.pick")}</option>
            {choices.map((m) => (
              <option key={m.id} value={m.id}>{m.name}</option>
            ))}
          </Select>
        </Field>
        <div className={styles.formTimeRow}>
          <Field label={t("schedule.start")} required>
            <Input
              type="time" value={startTime}
              onChange={(e) => setStartTime(e.target.value)}
              required
            />
          </Field>
          <Field label={t("schedule.end")} required>
            <Input
              type="time" value={endTime}
              onChange={(e) => setEndTime(e.target.value)}
              required
            />
          </Field>
        </div>
        <Field label={t("schedule.notesOptional")}>
          <Input
            type="text" maxLength={500}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </Field>
        <ModalActions>
          <Button
            type="button" tone="secondary"
            onClick={onClose} disabled={busy}
          >
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy}>
            {existing ? t("common.saveChanges") : t("schedule.addTitle")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}


// The week maths (mondayOfIso / addDaysIso / formatWeekRange) lives
// in lib/datetime, shared with every other period page.

function trimSeconds(hms: string): string {
  // "09:00:00" → "09:00".  Backend returns HH:MM:SS from Python
  // ``time.isoformat()``; we display HH:MM only.
  return hms.length >= 5 ? hms.slice(0, 5) : hms;
}
