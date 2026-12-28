import { Barcode } from "./ui";
import styles from "./ManagerCode.module.css";

/** A code someone types or scans into DineroBook Manager on a store
 * computer: what to do with it, its barcode, the code itself and how
 * long it works. Both codes on Account → Devices are shown this way. */
export function ManagerCode({ code, store, help, barcodeLabel, note }: {
  code: string;
  /** The one store it is for. */
  store?: string;
  help: string; barcodeLabel: string; note: string;
}) {
  return (
    <div className={styles.code}>
      {store && <p className={styles.store}>{store}</p>}
      <p className={styles.help}>{help}</p>
      <Barcode value={code.replace(/-/g, "")} label={barcodeLabel} />
      <code className={styles.codeText}>{code}</code>
      <p className={styles.note}>{note}</p>
    </div>
  );
}
