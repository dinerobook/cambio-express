import { getCurrentIdentity } from "../lib/auth";
import { formatDate } from "../lib/datetime";
import { linkOf, type WhatsNewEntry } from "../lib/whatsNew";
import { useT } from "../i18n";
import { AppLink, Empty, Modal, Pill } from "./ui";
import styles from "./WhatsNewModal.module.css";

/** The "What's new" list (UI-STANDARDS §12). Opened from the person's
 *  menu, never by itself. */
export function WhatsNewModal({
  open, onClose, entries, marked,
}: {
  open: boolean;
  onClose: () => void;
  entries: readonly WhatsNewEntry[];
  /** The entries that were new when it was opened. */
  marked: ReadonlySet<number>;
}) {
  const t = useT();
  const identity = getCurrentIdentity();
  return (
    <Modal open={open} onClose={onClose} title={t("whatsNew.title")}>
      {entries.length === 0 && <Empty>{t("whatsNew.none")}</Empty>}
      <ul className={styles.list}>
        {entries.map((e) => {
          const to = linkOf(e, identity);
          return (
            <li key={e.n} className={styles.entry}>
              <div className={styles.when}>
                <span>{formatDate(e.date)}</span>
                {marked.has(e.n) && <Pill tone="accent">{t("whatsNew.new")}</Pill>}
              </div>
              <h3 className={styles.title}>{t(e.title)}</h3>
              <p className={styles.body}>{t(e.body)}</p>
              {to && (
                <AppLink
                  to={to} className={styles.link} onClick={onClose}
                  aria-label={t("whatsNew.openNamed", { title: t(e.title) })}
                >
                  {t("whatsNew.open")} →
                </AppLink>
              )}
            </li>
          );
        })}
      </ul>
    </Modal>
  );
}
