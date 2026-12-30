import { useRef, useState, type FormEvent } from "react";

import {
  saveExpense, type Expense, type ExpenseOption, type ExpenseSection,
  type PaidBy, type SavedExpense,
} from "../api/expenses";
import { useSessionStatus } from "../api/account";
import { canDo } from "../lib/access";
import { apiErrorMessage } from "../lib/api";
import { isIsoDay } from "../lib/datetime";
import { HOW_PAID, expenseName } from "../lib/expenses";
import { couldBe } from "../lib/invoiceDates";
import { showFirstError } from "../lib/showFirstError";
import { useT, type MessageKey } from "../i18n";
import {
  Alert, Button, DateInput, Field, Input, Modal, ModalActions, MoneyInput,
  SegmentedControl, useToast,
} from "./ui";
import { PickOrAdd } from "./PickOrAdd";
import styles from "./ExpenseForm.module.css";

/** The words that change with what is typed: a bill the store paid, or
 *  money it earned outside the register. */
const WORDS: Record<ExpenseSection, Record<
  "add" | "edit" | "view" | "what" | "whatNeeded" | "nameHint" | "how"
  | "howNeeded" | "howHint" | "added" | "saved", MessageKey>> = {
  expense: {
    add: "exp.addTitle", edit: "exp.editTitle", view: "exp.viewTitle",
    what: "exp.what", whatNeeded: "exp.whatNeeded", nameHint: "exp.newNameHint",
    how: "exp.how", howNeeded: "exp.howNeeded", howHint: "exp.howHint",
    added: "exp.added", saved: "exp.saved",
  },
  income: {
    add: "exp.addIncomeTitle", edit: "exp.editIncomeTitle", view: "exp.income",
    what: "exp.whatIncome", whatNeeded: "exp.whatIncomeNeeded",
    nameHint: "exp.newIncomeHint",
    how: "exp.howIncome", howNeeded: "exp.howNeeded", howHint: "exp.howIncomeHint",
    added: "exp.addedIncome", saved: "exp.savedIncome",
  },
};

/** Where a paper of that kind goes, in a store that has the page. */
const GOES_ON: Record<string, { hint: MessageKey; page: string }> = {
  goods: { hint: "exp.goodsHint", page: "module_price_book" },
  fuel: { hint: "exp.fuelHint", page: "fuel_book" },
};

/** Add an expense or other income, change one, or (for someone who may
 *  only look) read it. A name the store does not have yet is typed here
 *  and made by the same save. */
export function ExpenseForm({
  section, row, options, day, readOnly, onClose, onSaved, onRefused,
}: {
  section: ExpenseSection;
  row: Expense | null;
  options: ExpenseOption[];
  /** The day a new one starts on. */
  day: string;
  readOnly: boolean;
  onClose: () => void;
  onSaved: (saved: SavedExpense) => void;
  /** Refused: the list may have changed since it was read. */
  onRefused: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const words = WORDS[section];
  const [slug, setSlug] = useState(row?.slug ?? "");
  // A name typed here instead of a pick; null = picking.
  const [newName, setNewName] = useState<string | null>(null);
  const [amount, setAmount] = useState(row ? row.amount_cents / 100 : 0);
  const [date, setDate] = useState(row?.day ?? day);
  const [how, setHow] = useState<PaidBy | "">(row?.paid_by ?? "");
  const [note, setNote] = useState(row?.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const hows = useRef<HTMLDivElement>(null);

  const mayName = canDo("expense_categories.update");
  const features = useSessionStatus().data?.features;
  const goesOn = Object.hasOwn(GOES_ON, slug) && features?.includes(GOES_ON[slug].page)
    ? GOES_ON[slug].hint : null;
  // The store's own names first, then the ones every store has. A name
  // deleted since stays on what it was on.
  const picks = options.filter((o) => o.section === section)
    .map((o) => ({ id: o.slug, name: expenseName(o.slug, o.name) }));
  if (row && !picks.some((p) => p.id === row.slug)) {
    picks.unshift({ id: row.slug, name: expenseName(row.slug, row.name) });
  }
  // Only one typed before the question was asked may stay without it.
  const mustSay = row == null || row.paid_by != null;
  const missing = {
    what: newName == null ? !slug : !newName.trim(),
    amount: amount <= 0,
    date: !isIsoDay(date) ? "exp.dateNeeded" as const
      : !couldBe(date) ? "invForm.dateWrong" as const : null,
    how: mustSay && !how,
  };

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy || readOnly) return;
    setTried(true);
    setError(null);
    if (missing.what || missing.amount || missing.date) {
      showFirstError(form.current ?? undefined);
      return;
    }
    if (missing.how) {
      hows.current?.querySelector("button")?.focus();
      return;
    }
    setBusy(true);
    const said = {
      section, day: date,
      slug: newName == null ? slug : "",
      new_name: newName?.trim() ?? "",
      amount_cents: Math.round(amount * 100),
      paid_by: how || null,
      note: note.trim(),
    };
    try {
      await saveExpense(said, row);
      toast({ message: t(row ? words.saved : words.added), tone: "success" });
      const { name = said.new_name } = picks.find((p) => p.id === said.slug) ?? {};
      onSaved({ ...said, name });
    } catch (err) {
      setError(apiErrorMessage(err, t("exp.saveFailed")));
      showFirstError(form.current ?? undefined);
      onRefused();
    } finally {
      setBusy(false);
    }
  }

  const whatWrong = tried && missing.what ? t(words.whatNeeded) : undefined;
  return (
    <Modal
      open onClose={onClose} disabled={busy}
      title={t(readOnly ? words.view : row ? words.edit : words.add)}
    >
      <form ref={form} onSubmit={onSubmit} className="ds-form" noValidate>
        {error && (
          <div data-save-error tabIndex={-1}><Alert tone="error">{error}</Alert></div>
        )}
        {newName == null ? (
          <PickOrAdd
            label={t(words.what)} required inPopup disabled={busy || readOnly}
            value={slug} onChange={setSlug} rows={picks}
            add={t("expCat.add")}
            onAdd={mayName && !readOnly ? () => setNewName("") : undefined}
            error={whatWrong}
            hint={readOnly ? undefined
              : goesOn ? t(goesOn)
                : mayName ? undefined : t("exp.askName")}
          />
        ) : (
          <div className={styles.naming}>
            <Field
              label={t("exp.newName")} required hint={t(words.nameHint)}
              error={tried && missing.what ? t("srv.nameNeeded") : undefined}
            >
              <Input
                value={newName} maxLength={60} disabled={busy} autoFocus
                onChange={(e) => setNewName(e.target.value)}
              />
            </Field>
            <Button tone="ghost" disabled={busy} onClick={() => setNewName(null)}>
              {t("exp.pickInstead")}
            </Button>
          </div>
        )}
        <Field
          label={t("exp.amount")} required
          error={tried && missing.amount ? t("exp.amountNeeded") : undefined}
        >
          <MoneyInput value={amount} disabled={busy || readOnly} onChange={setAmount} fullWidth />
        </Field>
        <Field
          label={t("exp.date")} required
          hint={readOnly ? undefined : t("exp.dateHint")}
          error={tried && missing.date ? t(missing.date) : undefined}
        >
          <DateInput
            value={date} disabled={busy || readOnly}
            onChange={(e) => setDate(e.target.value)}
          />
        </Field>
        <Field
          group label={t(words.how)} required={mustSay}
          hint={readOnly ? undefined : t(words.howHint)}
          error={tried && missing.how ? t(words.howNeeded) : undefined}
        >
          <SegmentedControl<PaidBy | "">
            ref={hows} fullWidth boxes disabled={busy || readOnly}
            aria-label={t(words.how)}
            value={how} onChange={setHow}
            options={HOW_PAID.map((h) => ({ value: h.value, label: t(h.label) }))}
          />
        </Field>
        <Field label={t("exp.note")}>
          <Input
            value={note} maxLength={200} disabled={busy || readOnly}
            onChange={(e) => setNote(e.target.value)}
          />
        </Field>
        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>
            {t(readOnly ? "common.close" : "common.cancel")}
          </Button>
          {!readOnly && (
            <Button type="submit" busy={busy}>{t(row ? "common.save" : words.add)}</Button>
          )}
        </ModalActions>
      </form>
    </Modal>
  );
}
