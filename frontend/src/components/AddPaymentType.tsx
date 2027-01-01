import { useState, type FormEvent } from "react";

import {
  saveStoreBookAccounts, type StoreBookAccounts, type StoreBookPaymentPlace,
} from "../api/storebook";
import { apiErrorMessage } from "../lib/api";
import { PAYMENT_PLACES, placeNote, placeOption } from "../lib/paymentPlaces";
import {
  Alert, Button, Field, Input, Modal, ModalActions, Select, useToast,
} from "./ui";
import { useT } from "../i18n";

// "Add payment type" on the Chart of accounts → Payment types (owner,
// 2026-12-24): a new store has no day close yet, and a close names only
// the ways of paying used that day. Three questions: the number and the
// name Passport has for it, and what kind of payment it is. Passport's other
// boxes for a tender (group, receipt text, NACS code…) are the
// register's own business and no figure here reads them.

export default function AddPaymentType({
  taken, onAdded, onClose,
}: {
  /** The numbers already in the list. */
  taken: string[];
  onAdded: (next: StoreBookAccounts) => void;
  onClose: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const [number, setNumber] = useState("");
  const [name, setName] = useState("");
  const [place, setPlace] = useState<StoreBookPaymentPlace | "">("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A new round puts the cursor back in the number box.
  const [round, setRound] = useState(0);

  // The register sends 8, not 008.
  const code = number.replace(/^0+(?=\d)/, "");
  const isTaken = taken.includes(code);
  const ready = code !== "" && !isTaken && name.trim() !== "" && place !== "";

  async function save(another: boolean) {
    if (busy || !ready) return;
    setBusy(true);
    setError(null);
    try {
      const next = await saveStoreBookAccounts({
        payment_types: [{ code, name: name.trim(), place, add: true }],
      });
      onAdded(next);
      // As the store has it now: every word with a capital.
      const made = next.payment_types.find((p) => p.code === code);
      toast({ message: t("pay.added", { name: made?.name || name.trim() }), tone: "success" });
      if (!another) {
        onClose();
        return;
      }
      setNumber("");
      setName("");
      setPlace("");
      setRound((n) => n + 1);
    } catch (err) {
      setError(apiErrorMessage(err, t("pay.addFailed")));
    } finally {
      setBusy(false);
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void save(false);
  }

  return (
    <Modal open onClose={onClose} disabled={busy} title={t("pay.addTitle")}>
      <form onSubmit={onSubmit} className="ds-form">
        {error && <Alert tone="error">{error}</Alert>}
        <Alert tone="info">{t("pay.add.where")}</Alert>
        <Field
          label={t("pay.col.number")} required hint={t("pay.add.numberHint")}
          error={isTaken ? t("pay.add.taken", { code }) : undefined}
        >
          <Input
            key={round} value={number} maxLength={10} required autoFocus
            inputMode="numeric" autoComplete="off"
            onChange={(e) => setNumber(e.target.value.replace(/[^A-Za-z0-9]/g, ""))}
          />
        </Field>
        <Field label={t("pay.add.name")} required>
          <Input
            value={name} maxLength={40} required autoComplete="off"
            placeholder={t("pay.namePlaceholder")}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field
          label={t("pay.add.kind")} required
          hint={place ? t(placeNote(place)) : undefined}
        >
          <Select
            value={place} required
            onChange={(e) => setPlace(e.target.value as StoreBookPaymentPlace)}
          >
            <option value="" disabled>{t("common.selectPlaceholder")}</option>
            {PAYMENT_PLACES.map((p) => (
              <option key={p} value={p}>{t(placeOption(p))}</option>
            ))}
          </Select>
        </Field>
        <ModalActions>
          <Button type="button" tone="secondary" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </Button>
          <Button
            type="button" tone="secondary" disabled={busy || !ready}
            onClick={() => { void save(true); }}
          >
            {t("pay.addAnother")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy || !ready}>
            {t("pay.addTitle")}
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
