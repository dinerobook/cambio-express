import { useState, type CSSProperties, type ReactNode } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";

import { canDo } from "../../lib/access";
import { useT } from "../../i18n";
import { Button, type ButtonTone } from "./Button";
import { leaves } from "./overlay";
import styles from "./RowActions.module.css";

/** One entry in a RowActions list. ``tone`` controls both the
 *  desktop ``Button`` tone and the mobile bottom-sheet tint —
 *  ``"primary"`` for the affirmative action, ``"warning"`` for
 *  amber, ``"info"`` for the info blue, ``"danger"`` for destructive
 *  actions. Defaults to ``"secondary"``. */
export type RowActionTone =
  | "secondary" | "primary" | "warning" | "info" | "danger";

export interface RowActionItem {
  label:    string;
  onClick:  () => void | Promise<void>;
  tone?:    RowActionTone;
  busy?:    boolean;
  disabled?: boolean;
  /** Hidden but kept in the list — useful when an action is
   *  conditional (e.g. "Approve" only when status=pending) but
   *  the caller wants the slot reserved for layout consistency.
   *  Defaults to false. */
  hidden?:  boolean;
  /** "resource.action" the action needs. Dropped from the row when
   *  the signed-in person lacks it — no access, no control. */
  perm?:    string;
}

/** A row with this many actions or more keeps one button and puts
 *  the rest behind "⋯" on desktop (owner, 2026-12-09, after the
 *  PaceUI study: four buttons on every row read as noise). */
export const ROW_ACTIONS_OVERFLOW_AT = 3;

/** Per-row action row that collapses into a bottom-sheet on
 *  narrow viewports. Use anywhere a table or list has 2+ row
 *  actions — keeps mobile UX consistent across the SPA.
 *
 *  Desktop: one or two actions are inline ``<Button size="sm">``s.
 *  Three or more: the first action that is not destructive stays a
 *  button and the rest open from a "⋯" menu (Radix DropdownMenu:
 *  keyboard, Escape, focus return), destructive ones last, in red,
 *  under a line.
 *  Mobile (≤36rem): single "Actions" button that opens a
 *  bottom sheet rendered through ``createPortal(..., document.body)``
 *  so ``position: fixed`` pins to the viewport even when the
 *  parent ``<PageShell>`` (with its ``.ds-page`` transform)
 *  would otherwise establish a containing block.
 *
 *  Optional ``label`` overrides the mobile trigger text
 *  (defaults to "Actions"). Optional ``title`` shows above
 *  the sheet — useful when the row identity isn't obvious
 *  ("Entry on May 15 09:00").
 */
export function RowActions({
  actions, label: labelProp, title, mobileTriggerTone = "secondary", size = "sm",
}: {
  actions: RowActionItem[];
  label?: string;
  title?: ReactNode;
  /** Tone of the mobile "Actions" trigger button. */
  mobileTriggerTone?: ButtonTone;
  /** "md" beside a page title, where every button is that size. */
  size?: "sm" | "md";
}) {
  const t = useT();
  const label = labelProp ?? t("common.actions");
  const [open, setOpen] = useState(false);
  const visible = actions.filter((a) => !a.hidden && (!a.perm || canDo(a.perm)));
  if (visible.length === 0) return null;

  const overflow = visible.length >= ROW_ACTIONS_OVERFLOW_AT;
  const lead = overflow ? (visible.find((a) => a.tone !== "danger") ?? visible[0]) : null;
  const inline = overflow ? [lead!] : visible;
  const rest = overflow ? visible.filter((a) => a !== lead) : [];
  const menuSafe = rest.filter((a) => a.tone !== "danger");
  const menuDanger = rest.filter((a) => a.tone === "danger");

  return (
    <>
      <div className={styles.desktopRow}>
        {inline.map((a) => (
          <Button
            key={a.label}
            size={size}
            tone={_desktopTone(a.tone)}
            busy={a.busy}
            disabled={a.disabled || a.busy}
            onClick={() => { void a.onClick(); }}
          >
            {a.label}
          </Button>
        ))}
        {overflow && (
          <DropdownMenu.Root>
            <DropdownMenu.Trigger asChild>
              <button
                type="button"
                className={`${styles.moreTrigger}${size === "md" ? ` ${styles.moreTriggerMd}` : ""}`}
                aria-label={t("common.moreActions")}
                title={t("common.moreActions")}
              >
                <MoreIcon />
              </button>
            </DropdownMenu.Trigger>
            <DropdownMenu.Portal>
              <DropdownMenu.Content
                className={`${styles.menu} ds-popover`}
                align="end"
                sideOffset={6}
              >
                {menuSafe.map((a) => (
                  <MenuItem key={a.label} action={a} />
                ))}
                {menuSafe.length > 0 && menuDanger.length > 0 && (
                  <DropdownMenu.Separator className={styles.menuSeparator} />
                )}
                {menuDanger.map((a) => (
                  <MenuItem key={a.label} action={a} />
                ))}
              </DropdownMenu.Content>
            </DropdownMenu.Portal>
          </DropdownMenu.Root>
        )}
      </div>

      <div className={styles.mobileTrigger}>
        <Button
          size={size} tone={mobileTriggerTone}
          onClick={() => setOpen(true)}
        >
          <span className={styles.triggerIcon}>···</span>
          {" "}
          {label}
        </Button>
      </div>

      {/* Bottom sheet = a Radix Dialog, so it gets real dialog
          semantics for free: focus trap, focus-return to the
          trigger, Escape + outside-click dismissal, body-scroll
          lock, aria-modal. The Content nests inside the Overlay
          so the existing align-to-bottom CSS keeps working. */}
      <Dialog.Root open={open} onOpenChange={setOpen}>
        <Dialog.Portal>
          <Dialog.Overlay ref={leaves} className={`${styles.sheetBackdrop} ds-scrim`}>
            <Dialog.Content
              className={`${styles.sheetCard} ds-rise ds-sheet`}
              aria-describedby={undefined}
            >
              <div className={styles.sheetGrip} />
              <Dialog.Title asChild>
                {title ? (
                  <div className={styles.sheetHeader}>{title}</div>
                ) : (
                  // Dialogs must have an accessible name even when
                  // the sheet has no visible header.
                  <span style={visuallyHidden}>{label}</span>
                )}
              </Dialog.Title>
              {visible.map((a) => (
                <button
                  key={a.label}
                  type="button"
                  className={`${styles.sheetItem} ${_sheetToneClass(a.tone)}`}
                  disabled={a.disabled || a.busy}
                  onClick={() => {
                    setOpen(false);
                    void a.onClick();
                  }}
                >
                  {a.busy ? `${a.label}…` : a.label}
                </button>
              ))}
            </Dialog.Content>
          </Dialog.Overlay>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}

function MenuItem({ action: a }: { action: RowActionItem }) {
  return (
    <DropdownMenu.Item
      className={`${styles.menuItem} ${a.tone === "danger" ? styles.menuItemDanger : ""}`}
      disabled={a.disabled || a.busy}
      onSelect={() => { void a.onClick(); }}
    >
      {a.busy ? `${a.label}…` : a.label}
    </DropdownMenu.Item>
  );
}

function MoreIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <circle cx="5" cy="12" r="1.8" />
      <circle cx="12" cy="12" r="1.8" />
      <circle cx="19" cy="12" r="1.8" />
    </svg>
  );
}

const visuallyHidden: CSSProperties = {
  position: "absolute",
  width: 1,
  height: 1,
  padding: 0,
  margin: -1,
  overflow: "hidden",
  clip: "rect(0 0 0 0)",
  whiteSpace: "nowrap",
  border: 0,
};


function _desktopTone(tone?: RowActionTone): ButtonTone {
  if (tone === "primary") return "primary";
  if (tone === "danger")  return "danger";
  // Inline buttons for warning / info use the
  // ``secondary`` outline; the tint difference is mobile-only
  // (where the bottom-sheet's color-coding matters more).
  return "secondary";
}


function _sheetToneClass(tone?: RowActionTone): string {
  if (tone === "primary") return styles.sheetTone_primary;
  if (tone === "warning") return styles.sheetTone_warning;
  if (tone === "info")    return styles.sheetTone_info;
  if (tone === "danger")  return styles.sheetTone_danger;
  return "";
}
