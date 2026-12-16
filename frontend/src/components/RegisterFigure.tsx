import { useT } from "../i18n";
import styles from "./RegisterFigure.module.css";

/** The register's figure under a box a person may type over: green
 *  with a tick while the box still holds it, red with a "not equal"
 *  mark once it differs (the mark carries the meaning, the colour
 *  only repeats it), and a "Use" button that takes it back.
 *
 *  The daily book and the fuel book both show it; the caller places
 *  it (`className`) and formats the figure (`value`: "$12.50",
 *  "508.114 gal"). */
export function RegisterFigure({
  id, value, differs, onUse, className, text: ownText,
}: {
  id?: string;
  value: string;
  /** The whole caption, said already, for a figure that is not the
   *  register's own (the Daily book's expected closing cash). */
  text?: string;
  differs: boolean;
  /** Left out when the box is read only: no button. */
  onUse?: () => void;
  className?: string;
}) {
  const t = useT();
  const text = ownText ?? t("sbDay.reg.value", { amount: value });
  return (
    <div
      id={id}
      className={[
        styles.reg, differs ? styles.differs : styles.match, className,
      ].filter(Boolean).join(" ")}
    >
      {differs
        ? <DiffersIcon label={t("sbDay.reg.differs")} />
        : <MatchIcon label={t("sbDay.reg.matches")} />}
      <span>{text}</span>
      {differs && onUse && (
        <button
          type="button"
          className={styles.use}
          title={t("sbDay.restore")}
          aria-label={`${t("sbDay.reg.use")}: ${text}`}
          onClick={onUse}
        >
          {t("sbDay.reg.use")}
        </button>
      )}
    </div>
  );
}

// Inline stroke SVGs (design system: stroke-width 2, round caps,
// currentColor, fill none). The marks carry a name, so the meaning is
// read out with the box and never rests on colour alone.
function MatchIcon({ label }: { label: string }) {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="3" strokeLinecap="round"
      strokeLinejoin="round" role="img" aria-label={label}>
      <path d="M5 12.5l4.5 4.5L19 7.5" />
    </svg>
  );
}

function DiffersIcon({ label }: { label: string }) {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="3" strokeLinecap="round"
      strokeLinejoin="round" role="img" aria-label={label}>
      <path d="M5 9h14M5 15h14M16 4L8 20" />
    </svg>
  );
}
