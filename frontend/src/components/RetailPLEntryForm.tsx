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

/** A name the store does not have yet ("Rent"): saving makes it. */
const NEW_EXPENSE = "new_expense";
const NEW_INCOME = "new_income";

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
  const [newName, setNewName] = useState("");
  const [slug, setSlug] = useState(row?.slug ?? "");
  const [date, setDate] = useState(row?.day ?? day);
  const [amount, setAmount] = useState(row ? row.amount_cents / 100 : 0);
  const [note, setNote] = useState(row?.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState(false);

  const bought = options.filter((o) => o.section === "cost" || o.section === "fuel");
  const groups: { label: string; rows: RetailPLOption[]; other?: [string, string] }[] = [
    {
      label: t("rpl.group.expense"),
      rows: options.filter((o) => o.section === "expense"),
      other: [NEW_EXPENSE, t("rpl.entry.otherExpense")],
    },
    { label: t("rpl.group.bought"), rows: bought },
    {
      label: t("rpl.group.income"),
      rows: options.filter((o) => o.section === "income"),
      other: [NEW_INCOME, t("rpl.entry.otherIncome")],
    },
  ];
  const naming = slug === NEW_EXPENSE || slug === NEW_INCOME;
  const nameless = naming && !newName.trim();
  // An amount typed on a category the store archived since keeps it.
  const gone = row != null && !options.some((o) => o.slug === row.slug);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTried(true);
    if (!slug || nameless || !date || amount <= 0) return;
    setBusy(true);
    setError(null);
    try {
      await saveRetailPLEntry(row?.id ?? null, {
        slug, day: date, amount_cents: Math.round(amount * 100), note: note.trim(),
        ...(naming ? { new_name: newName.trim() } : {}),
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
      title={row ? t("rpl.entry.editTitle") : t("rpl.addTitle")}
    >
      <form onSubmit={onSubmit} className="ds-form" noValidate>
        {error && <Alert tone="error">{error}</Alert>}
        <Field
          label={t("rpl.entry.what")} required
          error={tried && !slug ? t("rpl.entry.whatNeeded") : undefined}
        >
          <Select value={slug} disabled={busy} onChange={(e) => setSlug(e.target.value)}>
            <option value="" disabled>{t("common.selectPlaceholder")}</option>
            {gone && <option value={row.slug}>{entryKindName(row.slug, row.name)}</option>}
            {groups.map((g) => (
              <optgroup key={g.label} label={g.label}>
                {g.rows.map((o) => (
                  <option key={o.slug} value={o.slug}>{entryKindName(o.slug, o.name)}</option>
                ))}
                {g.other && <option value={g.other[0]}>{g.other[1]}</option>}
              </optgroup>
            ))}
          </Select>
        </Field>
        {naming && (
          <Field
            label={t("rpl.entry.newName")} required
            hint={t(slug === NEW_INCOME ? "rpl.entry.newIncomeHint" : "rpl.entry.newNameHint")}
            error={tried && nameless ? t("rpl.entry.newNameNeeded") : undefined}
          >
            <Input
              value={newName} maxLength={60} disabled={busy} autoFocus
              onChange={(e) => setNewName(e.target.value)}
            />
          </Field>
        )}
        <Field
          label={t("rpl.entry.amount")} required
          error={tried && amount <= 0 ? t("rpl.entry.amountNeeded") : undefined}
        >
          <MoneyInput value={amount} disabled={busy} onChange={setAmount} fullWidth />
        </Field>
        <Field
          label={t("rpl.entry.date")} hint={t("rpl.entry.dateHint")} required
          error={tried && !date ? t("rpl.entry.dateNeeded") : undefined}
        >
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
          <Button type="submit" busy={busy}>{t(row ? "common.save" : "rpl.addTitle")}</Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
