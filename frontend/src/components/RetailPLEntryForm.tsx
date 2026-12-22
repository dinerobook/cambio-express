import { useState, type FormEvent } from "react";

import {
  saveRetailPLEntry, type RetailPLEntry, type RetailPLOption,
} from "../api/retailPl";
import { apiErrorMessage } from "../lib/api";
import {
  Alert, Button, DateInput, Field, Input, Modal, ModalActions, MoneyInput,
  Select, useToast,
} from "./ui";
import { entryKindName } from "../lib/retailPl";
import { useT } from "../i18n";

/** Type an amount on the Retail P&L: the rent, the payroll, a fuel
 *  bill. A store with no bank and no reconciling has its whole
 *  statement this way; one with a bank may type beside it. */
export function RetailPLEntryForm({ row, options, day, onClose, onSaved }: {
  row: RetailPLEntry | null;
  options: RetailPLOption[];
  /** The day a new amount starts on. */
  day: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const [slug, setSlug] = useState(row?.slug ?? "");
  const [date, setDate] = useState(row?.day ?? day);
  const [amount, setAmount] = useState(row ? row.amount_cents / 100 : 0);
  const [note, setNote] = useState(row?.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState(false);

  const bought = options.filter((o) => o.section === "cost" || o.section === "fuel");
  const groups: { label: string; rows: RetailPLOption[] }[] = [
    { label: t("rpl.group.expense"), rows: options.filter((o) => o.section === "expense") },
    { label: t("rpl.group.bought"), rows: bought },
    { label: t("rpl.group.income"), rows: options.filter((o) => o.section === "income") },
  ];
  // An amount typed on a category the store archived since keeps it.
  const gone = row != null && !options.some((o) => o.slug === row.slug);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTried(true);
    if (!slug || !date || amount <= 0) return;
    setBusy(true);
    setError(null);
    try {
      await saveRetailPLEntry(row?.id ?? null, {
        slug, day: date, amount_cents: Math.round(amount * 100), note: note.trim(),
      });
      toast({ message: t("rpl.entry.saved"), tone: "success" });
      onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("rpl.entry.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose} disabled={busy}
      title={row ? t("rpl.entry.editTitle") : t("rpl.add")}
    >
      <form onSubmit={onSubmit} className="ds-form" noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <Field
          label={t("rpl.entry.what")} required
          error={tried && !slug ? t("rpl.entry.whatNeeded") : undefined}
        >
          <Select value={slug} disabled={busy} onChange={(e) => setSlug(e.target.value)}>
            <option value="" disabled>{t("rpl.entry.pick")}</option>
            {gone && <option value={row.slug}>{entryKindName(row.slug, row.name)}</option>}
            {groups.filter((g) => g.rows.length > 0).map((g) => (
              <optgroup key={g.label} label={g.label}>
                {g.rows.map((o) => (
                  <option key={o.slug} value={o.slug}>{entryKindName(o.slug, o.name)}</option>
                ))}
              </optgroup>
            ))}
          </Select>
        </Field>
        <Field
          label={t("rpl.entry.amount")} required
          error={tried && amount <= 0 ? t("rpl.entry.amountNeeded") : undefined}
        >
          <MoneyInput value={amount} disabled={busy} onChange={setAmount} fullWidth />
        </Field>
        <Field label={t("rpl.entry.date")} hint={t("rpl.entry.dateHint")} required>
          <DateInput value={date} disabled={busy} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Field label={t("rpl.entry.note")}>
          <Input
            value={note} maxLength={200} disabled={busy}
            onChange={(e) => setNote(e.target.value)}
          />
        </Field>
        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          <Button type="submit" busy={busy}>{t("common.save")}</Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
