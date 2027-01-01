import { useState } from "react";

import { useCustomerSearch, type CustomerRow } from "../api/customers";
import { useSuggestKeys } from "../lib/useSuggestKeys";
import { SuggestHeader, SuggestList, SuggestRow, SuggestStatus } from "./SuggestList";
import { Input } from "./ui";
import { useT } from "../i18n";

// Type-and-pick autocomplete for the sender name on the transfer
// form. Wraps `useCustomerSearch` and a small popover.
//
//  • The visible <input> mirrors the form's sender_name field.
//  • Typing 2+ chars opens a dropdown with up to 8 matches +
//    suggestions from the umbrella's customer directory.
//  • Picking a row calls `onPick(row)` so the parent form can
//    fill phone country / phone / address / dob + remember the
//    customer_id (so the umbrella upsert reuses the same row
//    instead of creating a duplicate).
//  • Continuing to type without picking just updates
//    `sender_name`, the customer_id stays null, and the upsert
//    will fall back to phone-based lookup or create a new row.

interface Props {
  value: string;
  onChange: (name: string) => void;
  onPick: (row: CustomerRow) => void;
  // Cleared to null when the user types a fresh value after a
  // pick so the upsert lookup falls back to phone-based dedupe
  // (matches legacy form behavior).
  onClearPickedId?: () => void;
  required?: boolean;
}

export default function SenderAutocomplete({
  value, onChange, onPick, onClearPickedId, required,
}: Props) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const { data, isFetching } = useCustomerSearch(value);

  // Cap the dropdown so a noisy fuzzy result doesn't dominate
  // the form. 8 is a sweet spot per the legacy autocomplete UX.
  const matches     = (data?.matches ?? []).slice(0, 8);
  const suggestions = (data?.suggestions ?? []).slice(0, 8 - matches.length);
  const all = [...matches, ...suggestions];

  const showList = open && value.length >= 2;
  const keys = useSuggestKeys({
    rows: all, open, close: () => setOpen(false), pick,
  });

  function pick(row: CustomerRow) {
    onPick(row);
    setOpen(false);
    keys.unmark();
  }

  const row = (c: CustomerRow, i: number, key: string) => (
    <SuggestRow
      key={key}
      name={c.full_name}
      meta={(
        <>
          <span className="ds-mono">
            {c.phone_country} {c.phone_number || "—"}
          </span>
          {c.home_store_name && (
            <span> · {t("transfer.fromStore", { store: c.home_store_name })}</span>
          )}
        </>
      )}
      active={keys.active === i}
      onMark={() => keys.mark(i)}
      onPick={() => pick(c)}
    />
  );

  return (
    <SuggestList
      open={showList}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) keys.unmark();
      }}
      label={t("transfer.existingCustomers")}
      box={(
        <Input
          type="text"
          value={value}
          onChange={(e) => {
            onChange(e.target.value);
            if (onClearPickedId) onClearPickedId();
            setOpen(true);
            keys.unmark();
          }}
          onFocus={() => setOpen(value.length >= 2)}
          onKeyDown={keys.onKeyDown}
          autoComplete="off"
          required={required}
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={showList}
        />
      )}
    >
      {/* Only while there is nothing to show: over the matches it came
          and went with every letter, and the list jumped. */}
      {isFetching && all.length === 0 && (
        <SuggestStatus>{t("transfer.searching")}</SuggestStatus>
      )}
      {!isFetching && all.length === 0 && (
        <SuggestStatus>{t("transfer.noCustomerMatches")}</SuggestStatus>
      )}
      {matches.length > 0 && (
        <SuggestHeader>{t("transfer.matches")}</SuggestHeader>
      )}
      {matches.map((c, i) => row(c, i, `m-${c.id}`))}
      {suggestions.length > 0 && (
        <SuggestHeader>{t("transfer.suggestions")}</SuggestHeader>
      )}
      {suggestions.map((c, j) => row(c, matches.length + j, `s-${c.id}`))}
    </SuggestList>
  );
}
