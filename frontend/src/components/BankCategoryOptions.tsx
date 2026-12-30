import { categoryLabel, type BankCategoryGroup } from "../api/bankSync";
import { useT, type MessageKey } from "../i18n";

// The <option> list for a bank-category picker, grouped the way
// the server groups it: what books a daily-book line, what feeds
// the month's P&L, and what is only a tag.
//
// Shared because there are two pickers over the same list — the
// "Then categorize as" field on the rule form and the per-row
// select on the transactions page — and they have to offer exactly
// the same thing. The list itself is never hard-coded here: it
// comes from GET /api/v2/bank/categories, which is also what the
// server validates against, and it carries the store's own names
// for its P&L lines and expense categories.
const GROUP_WORDS: Record<string, MessageKey> = {
  "Daily book": "bankCat.group.daily",
  "Monthly P&L": "bankCat.group.monthly",
  "Retail P&L: expenses": "bankCat.group.retailExpenses",
  "Retail P&L: other income": "bankCat.group.retailIncome",
  "Other (no daily-book impact)": "bankCat.group.other",
};

export function BankCategoryOptions({
  groups, current = "", labels,
}: {
  groups: BankCategoryGroup[] | undefined;
  /** What is picked now. One no longer offered (a deleted name, a
   *  business switched off) keeps its place, or the box would look
   *  empty. */
  current?: string;
  labels?: Map<string, string>;
}) {
  const t = useT();
  // Beside the shop's own Daily book, the money services' one says so.
  const both = (groups ?? []).some((g) => g.label.startsWith("Retail P&L"));
  const word = (label: string) => (
    both && label === "Daily book" ? t("bankCat.group.dailyMsb")
      : Object.hasOwn(GROUP_WORDS, label) ? t(GROUP_WORDS[label]) : label
  );
  const offered = (groups ?? []).some((g) => g.options.some((o) => o.slug === current));
  return (
    <>
      {(groups ?? []).map((g) => (
        <optgroup
          key={g.label}
          label={word(g.label)}
        >
          {g.options.map((o) => (
            <option key={o.slug} value={o.slug}>{categoryLabel(o)}</option>
          ))}
        </optgroup>
      ))}
      {current && !offered && (
        <option value={current}>{labels?.get(current) ?? current}</option>
      )}
    </>
  );
}
