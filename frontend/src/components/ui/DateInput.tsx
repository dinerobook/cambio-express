import { useRef, useState } from "react";
import * as Popover from "@radix-ui/react-popover";
import { DayPicker } from "react-day-picker";
import "react-day-picker/src/style.css";
import "./dayPicker.css";

import { isIsoDay, toIsoDate } from "../../lib/datetime";
import { Input } from "./Input";
import styles from "./DateInput.module.css";

/**
 * Date input with a calendar popover. Drop-in replacement for
 * `<Input type="date" />` — same value format (YYYY-MM-DD string),
 * same onChange signature, but with a consistent cross-browser
 * calendar picker styled for the design system.
 *
 * Falls back to the raw input value for manual typing.
 *
 * The calendar renders in a Radix Popover portal, so it is never
 * clipped by a scrolling parent (a Modal body, a table cell) and
 * flips above the field when there is no room below. It used to be
 * an absolutely-positioned child: inside a Modal it was cut off and
 * its full-screen click-catcher swallowed the scroll wheel, leaving
 * the person stuck with no way to pick a date.
 *
 * `isDayDisabled` greys out days that cannot be picked in the
 * calendar (a range of days to act on where some days are locked,
 * e.g. Developer → Delete files). A typed date is not stopped: the
 * page checks it and the server decides.
 */
export function DateInput({
  value,
  onChange,
  required,
  disabled,
  placeholder = "YYYY-MM-DD",
  isDayDisabled,
  ...rest
}: {
  value: string;
  onChange: (e: { target: { value: string } }) => void;
  required?: boolean;
  disabled?: boolean;
  placeholder?: string;
  /** `YYYY-MM-DD` → true for a day the calendar must not offer. */
  isDayDisabled?: (iso: string) => boolean;
  className?: string;
  style?: React.CSSProperties;
  "aria-label"?: string;
}) {
  const [open, setOpen] = useState(false);
  const anchorRef = useRef<HTMLDivElement>(null);

  // Half typed, or typed another way (12/01/2026): no day to show yet.
  const selected = isIsoDay(value) ? new Date(value + "T00:00:00") : undefined;

  function handleSelect(day: Date | undefined) {
    if (!day) return;
    onChange({ target: { value: toIsoDate(day) } });
    setOpen(false);
  }

  return (
    <Popover.Root open={open && !disabled} onOpenChange={setOpen}>
      <Popover.Anchor asChild>
        <div className={styles.wrapper} ref={anchorRef}>
          <Input
            type="text"
            value={value}
            onChange={onChange}
            // Sent to a refused date: the reason under it is read first, a
            // click opens the calendar over it.
            onFocus={(e) => {
              if (e.currentTarget.getAttribute("aria-invalid") !== "true") setOpen(true);
            }}
            onClick={() => !disabled && setOpen(true)}
            placeholder={placeholder}
            required={required}
            disabled={disabled}
            readOnly={false}
            className={`${styles.trigger} ${rest.className ?? ""}`}
            style={rest.style}
            aria-label={rest["aria-label"]}
            aria-haspopup="dialog"
            aria-expanded={open}
          />
          {/* The calendar mark says "this opens a picker" — the box
              alone read as a plain text field with a YYYY-MM-DD hint.
              Decorative: the input carries the name and the popup. */}
          <svg
            className={styles.icon}
            viewBox="0 0 24 24"
            width="16"
            height="16"
            aria-hidden="true"
            focusable="false"
          >
            <rect x="3" y="5" width="18" height="16" rx="2" />
            <line x1="3" y1="10" x2="21" y2="10" />
            <line x1="8" y1="3" x2="8" y2="7" />
            <line x1="16" y1="3" x2="16" y2="7" />
          </svg>
        </div>
      </Popover.Anchor>
      <Popover.Portal>
        <Popover.Content
          className={`${styles.popover} ds-popover db-calendar`}
          side="bottom"
          align="start"
          sideOffset={4}
          collisionPadding={8}
          // Keep the caret in the text field so typing still works.
          onOpenAutoFocus={(e) => e.preventDefault()}
          onCloseAutoFocus={(e) => e.preventDefault()}
          // A click back on the field is not "outside".
          onInteractOutside={(e) => {
            if (anchorRef.current?.contains(e.target as Node)) e.preventDefault();
          }}
        >
          <DayPicker
            mode="single"
            selected={selected}
            onSelect={handleSelect}
            defaultMonth={selected}
            disabled={isDayDisabled
              ? (day: Date) => isDayDisabled(toIsoDate(day))
              : undefined}
          />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
