import type { BookMonth } from "../lib/useBookMonth";
import { monthName } from "../lib/datetime";
import { PeriodStepper, Select } from "./ui";
import { useT } from "../i18n";

/** The store daily book's month: the two arrows, and a month and a year
 *  of its own to pick. Last year's month is one pick away, not twelve
 *  clicks (owner audit, 2026-12-17). */
export function StoreBookMonthStepper({ book }: { book: BookMonth }) {
  const t = useT();
  const { year, month, goTo, shift } = book;
  return (
    <PeriodStepper
      unit="month" variant="chevrons"
      onPrev={() => shift(-1)}
      onNext={() => shift(1)}
    >
      <Select
        aria-label={t("sbMonth.month")}
        value={month}
        onChange={(e) => goTo(year, Number(e.target.value))}
        style={{ width: "auto" }}
      >
        {Array.from({ length: 12 }, (_, i) => (
          <option key={i + 1} value={i + 1}>{monthName(i + 1)}</option>
        ))}
      </Select>
      <Select
        aria-label={t("sbMonth.year")}
        value={year}
        onChange={(e) => goTo(Number(e.target.value), month)}
        style={{ width: "auto" }}
      >
        {yearChoices(year).map((y) => (
          <option key={y} value={y}>{y}</option>
        ))}
      </Select>
    </PeriodStepper>
  );
}

/** The years the picker offers: the last six up to this one, and the
 *  shown year even when it is outside them (a link can point anywhere). */
function yearChoices(shown: number): number[] {
  const now = new Date().getFullYear();
  const years = new Set<number>([shown]);
  for (let y = now; y >= now - 5; y -= 1) years.add(y);
  return [...years].sort((a, b) => b - a);
}
