import { Field, Input, Select } from "./ui";
import { t, useT } from "../i18n";
import { US_STATES, type AddressKey, type AddressParts } from "../lib/address";
import styles from "./AddressFields.module.css";

/** The one address block (owner, 2026-12-07: the US standard on the
 *  user and the store): line 1, line 2, city, state, ZIP, with the
 *  web's autofill names so a browser can fill it in. Every part is
 *  optional; `addressErrors` (lib/address.ts) and the server
 *  (api/Core/Address.py) check a state and a ZIP when given.
 *  UI-STANDARDS §1 "Fields". */
export function AddressFields({
  value, onChange, errors = {}, disabled = false, legend, hint,
  line2 = true,
}: {
  value: AddressParts;
  onChange: (next: AddressParts, changed: AddressKey) => void;
  errors?: Partial<Record<AddressKey, string | null | undefined>>;
  disabled?: boolean;
  /** The block's heading; "Address" when left out. */
  legend?: string;
  /** Help under the heading ("Optional", …). */
  hint?: string;
  /** False where only a street line is wanted (a CTR filer). */
  line2?: boolean;
}) {
  useT(); // re-render on a language switch
  const set = (key: AddressKey) => (e: { target: { value: string } }) =>
    onChange({ ...value, [key]: e.target.value }, key);
  return (
    <fieldset className={styles.block} disabled={disabled}>
      <legend className={styles.legend}>{legend ?? t("address.title")}</legend>
      {hint && <p className={styles.hint}>{hint}</p>}
      <div className={styles.grid}>
        <div className={styles.wide}>
          <Field label={t("address.line1")} error={errors.address ?? undefined}>
            <Input
              value={value.address}
              maxLength={255}
              autoComplete="address-line1"
              placeholder={t("address.line1Placeholder")}
              onChange={set("address")}
            />
          </Field>
        </div>
        {line2 && (
          <div className={styles.wide}>
            <Field label={t("address.line2")} error={errors.address_line2 ?? undefined}>
              <Input
                value={value.address_line2}
                maxLength={255}
                autoComplete="address-line2"
                placeholder={t("address.line2Placeholder")}
                onChange={set("address_line2")}
              />
            </Field>
          </div>
        )}
        <Field label={t("address.city")} error={errors.city ?? undefined}>
          <Input
            value={value.city}
            maxLength={60}
            autoComplete="address-level2"
            onChange={set("city")}
          />
        </Field>
        <Field label={t("address.state")} error={errors.state ?? undefined}>
          <Select
            value={value.state}
            autoComplete="address-level1"
            onChange={set("state")}
          >
            <option value="">{t("address.statePick")}</option>
            {US_STATES.map(([code, name]) => (
              <option key={code} value={code}>{`${code} — ${name}`}</option>
            ))}
          </Select>
        </Field>
        <Field label={t("address.zip")} error={errors.zip_code ?? undefined}>
          <Input
            value={value.zip_code}
            maxLength={10}
            inputMode="numeric"
            autoComplete="postal-code"
            placeholder="77001"
            onChange={set("zip_code")}
          />
        </Field>
      </div>
    </fieldset>
  );
}
