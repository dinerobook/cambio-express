import { DateRangePicker, Field } from "./ui";
import type { IsoRange, RangePreset } from "../lib/dateRanges";
import { useT } from "../i18n";

/** The Dates field of the register's lists (Transactions, its Items
 *  view, Item movement): the kit `<DateRangePicker>` with the periods
 *  that fit the server's cap, in a `<Field>` that says what is wrong
 *  with a range the page will not ask for (the page works out
 *  `error` with `rangeProblem`, and holds the request while it is
 *  set). */
export function RegisterRangeField({
  start, end, onChange, error, presets, maxDays,
}: {
  start: string;
  end: string;
  onChange: (start: string, end: string) => void;
  /** Why the range cannot be read ("" when it can). */
  error: string;
  presets: readonly RangePreset[];
  maxDays: number;
}) {
  const t = useT();
  return (
    <Field label={t("posTx.dates")} error={error || undefined}>
      <DateRangePicker
        value={{ from: start, to: end }}
        onChange={(r: IsoRange) => onChange(r.from, r.to)}
        presets={presets}
        maxDays={maxDays}
        aria-label={t("posTx.dates")}
      />
    </Field>
  );
}
