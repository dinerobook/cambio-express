import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react";

import { Button } from "./Button";
import styles from "./PeriodStepper.module.css";
import { useT, type MessageKey } from "../../i18n";

const PREV: Record<PeriodUnit, MessageKey> = {
  day: "period.previousDay", week: "period.previousWeek", month: "period.previousMonth",
};
const NEXT: Record<PeriodUnit, MessageKey> = {
  day: "period.nextDay", week: "period.nextWeek", month: "period.nextMonth",
};

export type PeriodUnit = "day" | "week" | "month";

/** Previous / [middle] / next — the control every period page uses
 *  to walk its day, week or month.
 *
 *  The caller owns the period (URL param, state) and supplies the
 *  middle: a label, a month <Select>, a <DateInput>, a "Today" link.
 *  The stepper owns the buttons and what assistive tech hears —
 *  "Previous month" / "Next day" come from `unit`, never from
 *  the icon. The date maths lives next door in
 *  lib/datetime (`shiftMonth`, `addDaysIso`, `mondayOfIso`).
 *
 *  One look everywhere: two square chevron buttons. It stays on one
 *  line, so the middle is what shrinks.
 *
 *  `arrowKeys` binds ← / → on the window. It ignores keys typed
 *  into a field (so the caret still moves inside inputs) and
 *  modifier combos (⌘← is the browser's), and honours the disabled
 *  bounds — the same rules a button press follows. */
export function PeriodStepper({
  unit, onPrev, onNext, children, prevDisabled, nextDisabled,
  onToday, todayLabel, onCalendar,
  arrowKeys = false, fill = false,
}: {
  unit: PeriodUnit;
  onPrev: () => void;
  onNext: () => void;
  /** Between the arrows: the period's label or a picker. */
  children?: ReactNode;
  prevDisabled?: boolean;
  nextDisabled?: boolean;
  /** Renders a jump-to-now button after the next arrow. */
  onToday?: () => void;
  todayLabel?: string;
  /** Renders a "Back to calendar" icon button at the end — a day
   *  page's way back up to its month. */
  onCalendar?: () => void;
  arrowKeys?: boolean;
  /** Stretch across the container. Give the middle `flex: 1` to
   *  push the next / today buttons to the far edge. */
  fill?: boolean;
}) {
  const t = useT();
  const box = useRef<HTMLDivElement>(null);
  const pressed = useRef<"prev" | "next" | null>(null);
  const words = useRef("");
  // The new period comes in from the side of the arrow that was pressed,
  // once it is there: a day that first asks about unsaved changes may
  // stay. A period picked any other way does not move.
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const now = el.textContent + [...el.querySelectorAll("select")].map((s) => s.value).join();
    if (now === words.current) return;
    words.current = now;
    delete el.dataset.step;
    if (!pressed.current) return;
    void el.offsetWidth; // a second press moves it again
    el.dataset.step = pressed.current;
    pressed.current = null;
  });
  const go = (way: "prev" | "next") => {
    pressed.current = way;
    if (way === "prev") onPrev(); else onNext();
  };
  const prevLabel = t(PREV[unit]);
  const nextLabel = t(NEXT[unit]);

  // The listener is bound once; the latest callbacks + bounds are
  // read through a ref so a re-render never re-binds it.
  const latest = useRef({ go, prevDisabled, nextDisabled });
  useEffect(() => {
    latest.current = { go, prevDisabled, nextDisabled };
  });
  useEffect(() => {
    if (!arrowKeys) return;
    function onKey(e: KeyboardEvent) {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const el = document.activeElement as HTMLElement | null;
      const tag = el?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" ||
          el?.isContentEditable) {
        return;
      }
      const cur = latest.current;
      if (e.key === "ArrowLeft") {
        if (!cur.prevDisabled) cur.go("prev");
      } else if (!cur.nextDisabled) {
        cur.go("next");
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [arrowKeys]);

  const cls = [
    styles.stepper,
    fill ? styles.fill : "",
  ].filter(Boolean).join(" ");

  const keyHint = (k: string) => (arrowKeys ? ` (${k})` : "");

  return (
    <div ref={box} className={cls}>
      <button
        type="button" className={styles.iconBtn}
        onClick={() => go("prev")} disabled={prevDisabled}
        aria-label={prevLabel} title={`${prevLabel}${keyHint("←")}`}
      >
        <ChevronLeftIcon />
      </button>
      {children}
      <button
        type="button" className={styles.iconBtn}
        onClick={() => go("next")} disabled={nextDisabled}
        aria-label={nextLabel} title={`${nextLabel}${keyHint("→")}`}
      >
        <ChevronRightIcon />
      </button>
      {onToday && (
        <Button tone="secondary" size="sm" className={styles.today} onClick={() => { pressed.current = null; onToday(); }}>
          {todayLabel ?? t("calendar.today")}
        </Button>
      )}
      {onCalendar && <CalendarButton onClick={onCalendar} />}
    </div>
  );
}

function CalendarButton({ onClick }: { onClick: () => void }) {
  const t = useT();
  return (
    <button
      type="button" className={`${styles.iconBtn} ${styles.calendarBtn}`}
      onClick={onClick}
      aria-label={t("calendar.backToCalendar")} title={t("calendar.backToCalendar")}
    >
      <CalendarIcon />
    </button>
  );
}

// Inline stroke SVGs (design system: no emoji in controls;
// stroke-width 2, round caps, currentColor, fill none).
function ChevronLeftIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true">
      <path d="M15 18l-6-6 6-6" />
    </svg>
  );
}

function ChevronRightIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true">
      <path d="M9 18l6-6-6-6" />
    </svg>
  );
}

function CalendarIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true">
      <rect x="3" y="4" width="18" height="18" rx="2" />
      <path d="M16 2v4M8 2v4M3 10h18" />
    </svg>
  );
}
