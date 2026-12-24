import { useState, type FormEvent } from "react";

import { changeFigure } from "../api/retailPl";
import { apiErrorMessage } from "../lib/api";
import { fmtMoney2 } from "../lib/formatters";
import {
  Alert, Button, Field, Modal, ModalActions, MoneyInput, useToast,
} from "./ui";
import { useT } from "../i18n";

/** The figure being changed: one line in one month. */
export interface ChangedFigure {
  key: string;
  name: string;
  /** What counts now, in cents. */
  amount: number;
  /** The automatic figure, when a person already changed it. */
  auto: number | null;
}

/** Change a figure that filled itself. The box opens with the figure
 *  in it; what is saved counts, whatever the bank or the books send
 *  later, and one button goes back to the automatic one. */
export function RetailPLFigureForm({ figure, month, monthLabel, onClose, onSaved }: {
  figure: ChangedFigure;
  /** The month's first day. */
  month: string;
  monthLabel: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const t = useT();
  const toast = useToast();
  // A cost shows with a minus on the page and is typed without one, so a
  // minus is taken only where the figure itself is below zero.
  const below = figure.amount < 0 || (figure.auto ?? 0) < 0;
  const [amount, setAmount] = useState(figure.amount / 100);
  // An emptied box and a 0 look the same: 0.00 is saved on a second press.
  const [askedZero, setAskedZero] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(cents: number | null) {
    setBusy(true);
    setError(null);
    try {
      await changeFigure({ month, key: figure.key, amount_cents: cents });
      toast({
        message: cents == null ? t("rpl.fig.backDone") : t("rpl.fig.saved"),
        tone: "success",
      });
      onSaved();
    } catch (err) {
      setError(apiErrorMessage(err, t("rpl.fig.failed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open onClose={onClose} disabled={busy}
      title={t("rpl.fig.title", { name: figure.name, month: monthLabel })}
    >
      <form
        className="ds-form" noValidate
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          if (amount === 0 && figure.amount !== 0 && !askedZero) {
            setAskedZero(true);
            return;
          }
          void save(Math.round(amount * 100));
        }}
      >
        {error && <Alert tone="error">{error}</Alert>}
        {askedZero && amount === 0 && <Alert tone="warning">{t("rpl.fig.zero")}</Alert>}
        <Field
          label={t("rpl.entry.amount")}
          hint={t("rpl.fig.hint", {
            amount: fmtMoney2((figure.auto ?? figure.amount) / 100),
          })}
        >
          <MoneyInput
            value={amount} onChange={setAmount} disabled={busy}
            fullWidth allowNegative={below} placeholder="0.00"
          />
        </Field>
        <ModalActions>
          <Button tone="secondary" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          {figure.auto != null && (
            <Button tone="secondary" disabled={busy} onClick={() => { void save(null); }}>
              {t("rpl.fig.back")}
            </Button>
          )}
          <Button type="submit" busy={busy}>{t("common.save")}</Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
