import type { ReactNode } from "react";

import styles from "./StatusPage.module.css";

/** The one whole-page state (owner, 2026-12-09: "404 502 jitna bhi
 *  page ha bana k implement karo"): page not found, no access, a
 *  store page opened by a platform login, a page that crashed. A big
 *  code, one title, one sentence, and the way out — never a dead end.
 *
 *  Inside a page, a failed fetch stays the kit `<ErrorState>` with
 *  Retry; this is for when the page itself can't be shown. */
export function StatusPage({
  code, tone = "accent", title, body, actions,
}: {
  /** "404", "403", "500" — or a short word when there is no code. */
  code: ReactNode;
  tone?: "accent" | "error";
  title: ReactNode;
  body: ReactNode;
  /** One or two buttons; the first is the way forward. */
  actions: ReactNode;
}) {
  return (
    <main className={styles.page}>
      <section className={styles.card} aria-labelledby="status-page-title">
        <div className={styles.code} data-tone={tone} aria-hidden>{code}</div>
        <h1 id="status-page-title" className={styles.title}>{title}</h1>
        <p className={styles.body}>{body}</p>
        <div className={styles.actions}>{actions}</div>
      </section>
    </main>
  );
}
