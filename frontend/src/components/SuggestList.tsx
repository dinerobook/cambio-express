import { useRef, useState, type ReactNode } from "react";
import * as Popover from "@radix-ui/react-popover";

import styles from "./SuggestList.module.css";

// The list a box opens under itself while a person types: the
// customers of a sender's name (SenderAutocomplete), the store's items
// (FindItem).
//
// It renders in a Radix Popover portal, the same way the shared date
// field's calendar does (#935). It used to be an absolutely positioned
// child of the field, so the next card on the form painted over it and
// the matches could not be clicked (owner report 2026-10-13). In the
// portal it sits above every card and any Modal, flips above the field
// when there is no room below, and is never clipped by a scrolling
// parent. The keys that walk it are lib/useSuggestKeys.

export function SuggestList({
  open, onOpenChange, label, id, box, footer, children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** What the list holds, for a screen reader. */
  label: string;
  id?: string;
  /** The box it hangs under. */
  box: ReactNode;
  /** Under the matches: what to do when none is right. */
  footer?: ReactNode;
  children: ReactNode;
}) {
  const anchor = useRef<HTMLDivElement>(null);
  // It folds away as it was: a pick empties the search, and the list
  // would say "Searching…" on its way out.
  const [last, setLast] = useState({ children, footer });
  if (open && (last.children !== children || last.footer !== footer)) setLast({ children, footer });
  const shown = open ? { children, footer } : last;
  return (
    <Popover.Root open={open} onOpenChange={onOpenChange}>
      <Popover.Anchor asChild>
        <div ref={anchor}>{box}</div>
      </Popover.Anchor>
      <Popover.Portal>
        <Popover.Content
          className={`${styles.popover} ds-popover`}
          side="bottom"
          align="start"
          sideOffset={4}
          collisionPadding={8}
          // The caret stays in the box so typing keeps working.
          onOpenAutoFocus={(e) => e.preventDefault()}
          onCloseAutoFocus={(e) => e.preventDefault()}
          // A click back in the box is not "outside".
          onInteractOutside={(e) => {
            if (anchor.current?.contains(e.target as Node)) e.preventDefault();
          }}
        >
          <div role="listbox" id={id} aria-label={label}>{shown.children}</div>
          {shown.footer != null && <div className={styles.footer}>{shown.footer}</div>}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** "Searching…", or that nothing matches. */
export function SuggestStatus({ children }: { children: ReactNode }) {
  return <p className={styles.status}>{children}</p>;
}

export function SuggestHeader({ children }: { children: ReactNode }) {
  return <p className={styles.header}>{children}</p>;
}

export function SuggestRow({ id, name, meta, active, onMark, onPick }: {
  id?: string;
  name: ReactNode;
  meta: ReactNode;
  active: boolean;
  onMark: () => void;
  onPick: () => void;
}) {
  return (
    <button
      type="button"
      role="option"
      id={id}
      aria-selected={active}
      className={styles.row}
      data-active={active || undefined}
      onMouseEnter={onMark}
      onClick={onPick}
    >
      <span className={styles.name}>{name}</span>
      <span className={styles.meta}>{meta}</span>
    </button>
  );
}
