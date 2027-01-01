import type { ReactNode } from "react";

import { Card, SectionTitle } from "../ui";
import styles from "./dashboard.module.css";

/** A Dashboard card: a quiet title, one figure that reads from across
 *  the counter, and what it is made of. */
export function DashCard({ title, figure, tone, note, actions, children, split, testId }: {
  title: string;
  figure?: ReactNode;
  /** `quiet`: words in place of a figure. */
  tone?: "negative" | "quiet";
  /** The line under the figure. */
  note?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  /** Figure on the left, chart on the right, where there is room. */
  split?: boolean;
  testId?: string;
}) {
  return (
    <Card className={split ? `${styles.card} ${styles.split}` : styles.card}>
      <div className={styles.head} data-testid={testId}>
        <div className={styles.lead}>
          <SectionTitle quiet>{title}</SectionTitle>
          {figure != null && <div className={styles.figure} data-tone={tone}>{figure}</div>}
          {note && <div className={styles.note}>{note}</div>}
        </div>
        {actions}
      </div>
      {children}
    </Card>
  );
}
