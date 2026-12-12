import styles from "./Caret.module.css";

/** The one open / close arrow: points right when closed, down when
 *  open. `<Accordion>` draws it in its header and a report row that
 *  opens to its entries draws it beside the row's first value.
 *  Decorative: the control that holds it announces open / closed
 *  (`aria-expanded`). */
export function Caret({ open }: { open?: boolean }) {
  return (
    <span className={open ? `${styles.caret} ${styles.open}` : styles.caret} aria-hidden="true">
      <svg
        viewBox="0 0 24 24" stroke="currentColor" fill="none"
        strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
        width="14" height="14"
      >
        <polyline points="9 18 15 12 9 6" />
      </svg>
    </span>
  );
}
