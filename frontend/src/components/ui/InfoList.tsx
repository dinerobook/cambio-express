import type { ReactNode } from "react";

import styles from "./InfoList.module.css";

/** Read-only facts as label / value rows (owner, 2026-12-09, after the
 *  PaceUI study): the label muted on the left, the value on the right,
 *  a thin line between rows. A `<dl>`, so a screen reader reads each
 *  pair together.
 *
 *  The ONE way to show facts a person cannot edit — a transfer's
 *  details, the plan on Billing, a profile's role and dates. Never a
 *  disabled text box (it reads as a field you are not allowed to
 *  fill), never a page's own row component. */
export function InfoList({ children }: { children: ReactNode }) {
  return <dl className={styles.list}>{children}</dl>;
}

export function InfoRow({
  label, value, mono, money, emphasis,
}: {
  label: ReactNode;
  value: ReactNode;
  /** Numbers, money, IDs and dates: JetBrains Mono. */
  mono?: boolean;
  /** An amount or a count: mono, on one line; a long label wraps beside it. */
  money?: boolean;
  /** The figure the list is about (a total): mono, bold, accent. */
  emphasis?: boolean;
}) {
  const valueClass = emphasis ? styles.emphasis
    : money ? styles.money : mono ? styles.mono : styles.value;
  return (
    <div className={styles.row}>
      <dt className={styles.label}>{label}</dt>
      <dd className={valueClass}>{value}</dd>
    </div>
  );
}
