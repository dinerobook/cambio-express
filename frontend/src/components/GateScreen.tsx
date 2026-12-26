import type { ReactNode } from "react";

import styles from "./GateScreen.module.css";

/** A whole window that says why the app is not open and what the person
 *  can do: a mark, one line, one explanation, the buttons. The shell
 *  shows it instead of the sidebar and the page (StoreGate, and
 *  CheckAppOnly in the Check Desk Windows app). */
export function GateScreen({ mark, title, children, actions }: {
  mark: ReactNode;
  title: ReactNode;
  children: ReactNode;
  actions: ReactNode;
}) {
  return (
    <div className={styles.wrap}>
      <div className={styles.card}>
        <div className={styles.mark} aria-hidden="true">{mark}</div>
        <h1 className={styles.title}>{title}</h1>
        <p className={styles.body}>{children}</p>
        <div className={styles.actions}>{actions}</div>
      </div>
    </div>
  );
}
