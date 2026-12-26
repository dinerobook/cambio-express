import type { CountedItem } from "../api/catalog";
import { fmtQuantity } from "../lib/formatters";
import {
  CASE, countBoxes, countTotal, isScanCode, type Counts,
} from "../lib/stockCount";
import { Field, Input } from "./ui";
import styles from "./CountBoxes.module.css";
import { t, tn, useT } from "../i18n";

/** The boxes to count an item in (cartons, cases, loose ones) and what
 *  they come to together: the Count stock page and "Count now" on an
 *  item. Enter anywhere in them saves. */
export function CountBoxes({ item, counts, onChange, onEnter }: {
  item: CountedItem;
  counts: Counts;
  onChange: (next: Counts) => void;
  onEnter: () => void;
}) {
  useT(); // re-render on a language switch
  const boxes = countBoxes(item);
  const total = countTotal(item, counts);
  return (
    <>
      <div className={styles.boxes}>
        {boxes.map(({ key, units, name }) => (
          <Field
            key={key}
            label={name || (key === CASE ? t("count.cases")
              : t(boxes.length > 1 ? "count.loose" : "count.howMany"))}
            hint={units > 1 ? t("count.holds", { units: fmtQuantity(units) }) : undefined}
            error={isScanCode(counts[key] ?? "") ? t("count.isCode") : undefined}
          >
            <Input
              type="text" inputMode="numeric" name={key} maxLength={20}
              className={styles.box} autoComplete="off"
              value={counts[key] ?? ""}
              onChange={(e) => onChange({
                ...counts, [key]: e.target.value.replace(/\D/g, ""),
              })}
              onKeyDown={(e) => {
                if (e.key !== "Enter") return;
                e.preventDefault();
                onEnter();
              }}
            />
          </Field>
        ))}
      </div>
      {boxes.length > 1 && (
        <p className={styles.total} aria-live="polite">
          {total == null ? t("count.addsUp")
            : tn("count.total", total, fmtQuantity)}
        </p>
      )}
    </>
  );
}
