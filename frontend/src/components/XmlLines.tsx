import styles from "./XmlLines.module.css";

/** A register file's text with a line number in front of every line
 *  (CSS draws the numbers, so copying the text never picks them up).
 *  Shown as text only: React escapes it. */
export function XmlLines({ text }: { text: string }) {
  const lines = text.split(/\r?\n/);
  return (
    <pre className={styles.xml} data-testid="developer-xml">
      {lines.map((line, i) => (
        <span key={i} className={styles.line}>{line}{"\n"}</span>
      ))}
    </pre>
  );
}
