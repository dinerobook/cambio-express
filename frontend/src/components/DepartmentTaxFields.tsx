import type { Department } from "../api/dayclose";
import { taxText } from "../lib/departmentTypes";
import type { DepartmentTax } from "../lib/useDepartmentTax";
import { Alert, Field, Input, SegmentedControl } from "./ui";
import { useT } from "../i18n";
import styles from "./DepartmentAnswerFields.module.css";

/** Taxable / Non taxable and the percent, or the word that a new type
 *  takes them off. */
export function DepartmentTaxFields({ tax, existing, disabled = false }: {
  tax: DepartmentTax;
  existing: Department | null;
  disabled?: boolean;
}) {
  const t = useT();
  if (tax.loses && existing) {
    return (
      <Alert tone="warning">
        {t("dept.typePick.takesOff", { what: taxText(existing) })}
      </Alert>
    );
  }
  if (!tax.allowed) return null;
  return (
    <div className={styles.pair}>
      <div className="ds-field">
        <span className="ds-field__label">{t("dept.taxLabel")}</span>
        <SegmentedControl<"yes" | "no">
          fullWidth aria-label={t("dept.taxLabel")} disabled={disabled}
          value={tax.taxable ? "yes" : "no"}
          onChange={(next) => tax.setTaxable(next === "yes")}
          options={[
            { value: "yes", label: t("dept.taxable") },
            { value: "no", label: t("dept.nonTaxable") },
          ]}
        />
      </div>
      {tax.taxable && (
        <Field label={t("dept.taxRate")} tip={t("dept.taxRateTip")} error={tax.rateError}>
          <Input
            type="text" inputMode="decimal" maxLength={8} placeholder="8.25"
            className={styles.percent} value={tax.rateText} disabled={disabled}
            onChange={(e) => tax.setRateText(e.target.value)}
            onBlur={tax.checkRate}
          />
        </Field>
      )}
    </div>
  );
}
