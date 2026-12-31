import { useState, type FormEvent } from "react";

import { createVendor, updateVendor, type Vendor } from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import {
  Alert, Button, Field, InfoTip, Input, Modal, ModalActions, useToast,
} from "./ui";
import styles from "./PriceBookForms.module.css";
import { t, useT } from "../i18n";

// The vendor popup: Price book → Vendors, and wherever a form picks a
// vendor (an item's form, a purchase invoice).

// ── Vendor popup (add / edit one vendor) ─────────────────────

export function VendorModal({
  open, existing, onClose, onDone,
}: {
  open: boolean;
  existing: Vendor | null;
  onClose: () => void;
  /** Saved: the vendor as the server now has it. */
  onDone: (vendor: Vendor) => void;
}) {
  useT(); // re-render on a language switch
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={existing ? t("pb.editRow", { name: existing.name }) : t("pb.addVendorTitle")}
    >
      {open && (
        // Keyed remount resets the form per open/target — prefill
        // via initializers, no state-sync effect needed.
        <VendorForm
          key={existing?.id ?? "new"}
          existing={existing}
          onClose={onClose}
          onDone={onDone}
        />
      )}
    </Modal>
  );
}

function VendorForm({
  existing, onClose, onDone,
}: {
  existing: Vendor | null;
  onClose: () => void;
  onDone: (vendor: Vendor) => void;
}) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const [name, setName] = useState(existing?.name ?? "");
  const [contact, setContact] = useState(existing?.contact_name ?? "");
  const [phone, setPhone] = useState(existing?.phone ?? "");
  const [email, setEmail] = useState(existing?.email ?? "");
  const [account, setAccount] = useState(existing?.account_number ?? "");
  const [notes, setNotes] = useState(existing?.notes ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    e.stopPropagation(); // never the invoice form behind the popup
    setBusy(true);
    setError(null);
    const body = {
      name: name.trim(),
      contact_name: contact.trim(),
      phone: phone.trim(),
      email: email.trim(),
      account_number: account.trim(),
      notes: notes.trim(),
    };
    try {
      const result = existing
        ? await updateVendor(existing.id, body)
        : await createVendor(body);
      toast({
        message: t(existing ? "pb.vendorSaved" : "pb.vendorAdded", { name: result.vendor.name }),
        tone: "success",
      });
      onDone(result.vendor);
    } catch (err) {
      setError(apiErrorMessage(err, t("pb.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="ds-form">
      {error && <Alert tone="error">{error}</Alert>}
      <Field label={t("pb.vendorName")} required>
        <Input
          type="text" value={name} required maxLength={120}
          onChange={(e) => setName(e.target.value)}
        />
      </Field>
      <div className={styles.fieldGrid}>
        <Field label={t("pb.contact")}>
          <Input
            type="text" value={contact} maxLength={120}
            onChange={(e) => setContact(e.target.value)}
          />
        </Field>
        <Field label={t("pb.phone")}>
          <Input
            type="tel" value={phone} maxLength={30}
            onChange={(e) => setPhone(e.target.value)}
          />
        </Field>
        <Field label={t("pb.email")}>
          <Input
            type="email" value={email} maxLength={200}
            onChange={(e) => setEmail(e.target.value)}
          />
        </Field>
        <Field
          label={
            <>
              {t("pb.account")}
              <InfoTip text={t("pb.accountTip")} />
            </>
          }
        >
          <Input
            type="text" value={account} maxLength={60}
            onChange={(e) => setAccount(e.target.value)}
          />
        </Field>
      </div>
      <Field label={t("pb.notes")}>
        <Input
          type="text" value={notes} maxLength={500}
          onChange={(e) => setNotes(e.target.value)}
        />
      </Field>
      <ModalActions>
        <Button tone="secondary" type="button" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" busy={busy} disabled={busy}>
          {existing ? t("common.saveChanges") : t("pb.addVendorTitle")}
        </Button>
      </ModalActions>
    </form>
  );
}
