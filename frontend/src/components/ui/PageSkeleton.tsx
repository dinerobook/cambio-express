import { useT } from "../../i18n";
import { PageShell } from "./PageShell";
import styles from "./PageSkeleton.module.css";

/** A grey outline of a page while it loads (owner, 2026-12-09, after
 *  the PaceUI study): a title, a row of figure cards and a table, in
 *  the shimmer the kit's `TableSkeleton` uses. It stands where the
 *  page will be, so the eye already knows where things go, instead of
 *  a lone "Loading…" in the corner.
 *
 *  - The shell shows it while a page's code loads (App.tsx).
 *  - A page that has drawn its own title passes `header={false}`: the
 *    outline then sits in that page's PageShell, with no padding of
 *    its own; with the title it brings its own PageShell.
 *  Small in-card waits keep the kit `<Loading />`. */
export function PageSkeleton({ header = true }: { header?: boolean }) {
  const t = useT();
  const body = (
    <div className={styles.page} aria-busy="true" role="status">
      <span className={styles.srOnly}>{t("common.loading")}</span>
      {header && (
        <div className={styles.head} aria-hidden>
          <div className={`ds-skel ${styles.crumb}`} />
          <div className={`ds-skel ${styles.title}`} />
          <div className={`ds-skel ${styles.sub}`} />
        </div>
      )}
      <div className={styles.kpis} aria-hidden>
        {[0, 1, 2].map((i) => (
          <div key={i} className={styles.kpi}>
            <div className={`ds-skel ${styles.kpiLabel}`} />
            <div className={`ds-skel ${styles.kpiValue}`} />
          </div>
        ))}
      </div>
      <div className={styles.card} aria-hidden>
        <div className={`ds-skel ${styles.toolbar}`} />
        {[0, 1, 2, 3, 4].map((i) => (
          <div key={i} className={styles.row}>
            <div className={`ds-skel ${styles.cellWide}`} />
            <div className={`ds-skel ${styles.cell}`} />
            <div className={`ds-skel ${styles.cell}`} />
            <div className={`ds-skel ${styles.cellShort}`} />
          </div>
        ))}
      </div>
    </div>
  );
  return header ? <PageShell>{body}</PageShell> : body;
}
