import { useRef, useState } from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Link } from "react-router-dom";

import { canAccess, canDo } from "../../lib/access";
import { useT } from "../../i18n";
import { Button, ButtonLink } from "./Button";
import styles from "./AddMenu.module.css";

export interface AddMenuItem {
  label: string;
  /** In-app path, a `/new` page or a list with `?add=1`. */
  to: string;
  /** "resource.action" the add needs, beyond opening `to`. */
  perm?: string;
}

/** "+ New" for a page with more than one thing to add: the button
 *  itself opens into the menu and its plus turns into a close.
 *
 *  Each entry is gated like a `<ButtonLink>`. With one entry left it
 *  is that plain button, so nobody presses twice for one thing; with
 *  none it is not there. One thing to add on the page: use `<Button>`.
 */
export function AddMenu({ items, menuOnly = false }: {
  items: AddMenuItem[];
  /** The page has its own button for a single thing (the Dashboard's
   *  "+ New transfer" beside today's list): show only a real menu. */
  menuOnly?: boolean;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const mine = items.filter((i) => canAccess(i.to) && (!i.perm || canDo(i.perm)));
  if (mine.length === 0 || (menuOnly && mine.length === 1)) return null;
  if (mine.length === 1) {
    return <ButtonLink tone="primary" to={mine[0].to}>{`+ ${mine[0].label}`}</ButtonLink>;
  }
  return (
    <DropdownMenu.Root open={open} onOpenChange={setOpen}>
      {/* A finger opens it when the tap is over. Opened as the finger
          comes down, the menu lay under it, and the tap's own click then
          closed it again (owner's phone, 2027-01-01). */}
      <DropdownMenu.Trigger
        asChild
        onPointerDown={(e) => { if (e.pointerType !== "mouse") e.preventDefault(); }}
        onClick={() => setOpen(true)}
      >
        <Button ref={button} className={styles.trigger}><Plus />{t("common.new")}</Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        {/* Laid over the button. Near the left edge of a phone it runs to
            the right of it, and close to either edge it is moved over:
            where the button lies in it is measured, never assumed. */}
        <DropdownMenu.Content
          ref={(menu) => { if (menu && button.current) overButton(menu, button.current); }}
          className={styles.menu} align="end" sideOffset={-40} collisionPadding={EDGE}
        >
          {/* The press that opened the menu is let go on this row, which
              lies where the button was: that is not a pick. */}
          <DropdownMenu.Item
            className={styles.head} aria-label={t("common.close")}
            onPointerUp={(e) => e.preventDefault()}
          >
            <Plus />{t("common.new")}
          </DropdownMenu.Item>
          {mine.map((i) => (
            <DropdownMenu.Item key={i.to} asChild>
              <Link to={i.to} className={styles.item}>{i.label}</Link>
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

const EDGE = 8;

/** Where the button lies in its menu, for the opening and the closing
 *  (AddMenu.module.css): Radix puts the menu's right edge on the
 *  button's and moves it over to stay this far from the window's. */
function overButton(menu: HTMLElement, button: HTMLElement) {
  const at = button.getBoundingClientRect();
  const width = menu.offsetWidth;
  const right = document.documentElement.clientWidth - EDGE;
  const left = Math.max(EDGE, Math.min(at.right, right) - width);
  menu.style.setProperty("--from-left", `${at.left - left}px`);
  menu.style.setProperty("--from-right", `${left + width - at.right}px`);
}

function Plus() {
  return (
    <svg className={styles.plus} width="16" height="16" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true">
      <path d="M12 5v14M5 12h14" />
    </svg>
  );
}
