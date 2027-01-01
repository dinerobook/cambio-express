import { useRef, useState, type ReactElement, type ReactNode } from "react";
import * as Popover from "@radix-ui/react-popover";

import { PressCatcher } from "./PressCatcher";
import styles from "./PanelButton.module.css";

/** A button that opens a panel of controls under it: a list's Filters,
 *  the Dashboard's Customize. The change applies while the panel stays
 *  open; a press beside it only closes it. */
export function PanelButton({
  trigger, title, head, align = "start", children,
}: {
  /** The button: it gets the open / closed state. */
  trigger: ReactElement;
  /** The panel's name, its first line. */
  title: string;
  /** Beside the name ("Clear all"). */
  head?: ReactNode;
  align?: "start" | "end";
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>{trigger}</Popover.Trigger>
      {open && <PressCatcher />}
      <Popover.Portal>
        <Popover.Content
          ref={panel}
          className={`${styles.panel} ds-popover`}
          side="bottom" align={align} sideOffset={6} collisionPadding={8}
          aria-label={title}
          // The panel itself takes the focus: landing on a date box
          // would open its calendar over the other controls.
          onOpenAutoFocus={(e) => { e.preventDefault(); panel.current?.focus(); }}
        >
          <div className={styles.head}>
            <strong>{title}</strong>
            {head}
          </div>
          {children}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
