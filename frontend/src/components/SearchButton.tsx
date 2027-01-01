import { useT } from "../i18n";
import { OPEN_COMMAND_PALETTE, type PaletteOrigin } from "./CommandPalette";
import styles from "./SearchButton.module.css";

/** The key caps, printed as on the keyboard in every language. */
const MAC_KEYS = "⌘K";
const PC_KEYS = "Ctrl K";
/** The same shortcut for assistive tech (`aria-keyshortcuts` names). */
const MAC_SHORTCUT = "Meta+K";
const PC_SHORTCUT = "Control+K";

function isMac(): boolean {
  return typeof navigator !== "undefined"
    && /Mac|iPhone|iPad|iPod/.test(navigator.platform || navigator.userAgent);
}

/** The top bar's way into the page search (owner, 2026-12-09, after
 *  the PaceUI study): the command palette was there but only for
 *  people who knew Ctrl K. One click opens it; the key cap teaches the
 *  shortcut. On a phone it is the magnifier alone. */
export function SearchButton() {
  const t = useT();
  const mac = isMac();
  return (
    <button
      type="button"
      className={styles.search}
      aria-label={t("shell.searchPages")}
      aria-keyshortcuts={mac ? MAC_SHORTCUT : PC_SHORTCUT}
      onClick={(e) => {
        const box = e.currentTarget.getBoundingClientRect();
        const detail: PaletteOrigin = {
          left: box.left, right: window.innerWidth - box.right, height: box.height,
        };
        window.dispatchEvent(new CustomEvent(OPEN_COMMAND_PALETTE, { detail }));
      }}
    >
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
        stroke="currentColor" strokeWidth="2" strokeLinecap="round"
        strokeLinejoin="round" aria-hidden="true">
        <circle cx="11" cy="11" r="7" />
        <path d="m20 20-3.5-3.5" />
      </svg>
      <span className={styles.label}>{t("shell.searchPages")}</span>
      <kbd className={styles.keys} aria-hidden="true">{mac ? MAC_KEYS : PC_KEYS}</kbd>
    </button>
  );
}
