import { useState, type FormEvent } from "react";

import {
  createItem, createVendor, lookupScanCode, updateVendor,
  type PriceBookItem, type ScanLookup, type Vendor,
} from "../api/catalog";
import type { Department } from "../api/dayclose";
import { apiErrorMessage } from "../lib/api";
import { bodyOf, EMPTY_ITEM, type ItemDraft } from "../lib/itemForm";
import {
  Alert, Button, Field, InfoTip, Input, Modal, ModalActions,
  MoneyInput, Select, useToast,
} from "./ui";
import styles from "./PriceBookForms.module.css";
import { t, useT } from "../i18n";

// The price book's popups: a vendor (Price book → Vendors, "+ Vendor"
// on the item page, "+ New vendor" on a purchase invoice) and the
// short new item an invoice line with an unknown code adds.

/** A code scanned elsewhere (an invoice line) that the new item
 *  starts from: the code, what the shared lookup said about it and
 *  the vendor it came from. */
export interface ItemPrefill {
  code: string;
  scan: ScanLookup | null;
  vendorId?: number | null;
}

// ── New item popup (the purchase invoice's unknown code) ─────

/** The few answers an invoice line needs to go on. Everything else
 *  about the item waits for its own page (routes/ItemPage.tsx). */
export function NewItemModal({
  prefill, departments, vendors, onClose, onDone,
}: {
  prefill: ItemPrefill;
  departments: Department[];
  vendors: Vendor[];
  onClose: () => void;
  /** The item the line is for: the new one, or one the store already
   *  had under the code. */
  onDone: (item: PriceBookItem) => void;
}) {
  useT(); // re-render on a language switch
  const toast = useToast();
  const [d, setDraft] = useState<ItemDraft>({
    ...EMPTY_ITEM,
    code: prefill.code,
    name: prefill.scan?.product?.name ?? "",
    size: prefill.scan?.product?.size ?? "",
    vendorId: prefill.vendorId != null ? String(prefill.vendorId) : "",
  });
  const set = (change: Partial<ItemDraft>) =>
    setDraft((cur) => ({ ...cur, ...change }));
  const [scan, setScan] = useState<ScanLookup | null>(prefill.scan);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function lookUp() {
    const code = d.code.trim();
    if (!code || code === scan?.code) return;
    try {
      const found = await lookupScanCode(code);
      setScan(found);
      const product = found.product;
      if (product && !d.name.trim()) set({ name: product.name, size: product.size });
    } catch {
      setScan(null); // a failed lookup never blocks typing it in
    }
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    // React carries a popup's submit up to the page's own <form> (the
    // invoice form): stop it here so it never saves the invoice too.
    e.stopPropagation();
    setBusy(true);
    setError(null);
    try {
      const { item } = await createItem(bodyOf(d));
      toast({ message: t("pb.itemAdded", { name: item.name }), tone: "success" });
      onDone(item);
    } catch (err) {
      setError(apiErrorMessage(err, t("pb.saveFailed")));
      setBusy(false);
    }
  }

  const theirs = scan?.item ?? null;
  return (
    <Modal open onClose={onClose} title={t("pb.addItemTitle")}>
      <form onSubmit={onSubmit} className="ds-form">
        {error && <Alert tone="error">{error}</Alert>}
        {theirs && (
          <Alert tone="warning">
            {t("pb.scanExists", { name: theirs.name, code: theirs.pos_code })}{" "}
            <Button tone="secondary" size="sm" onClick={() => onDone(theirs)}>
              {t("pb.scanUse")}
            </Button>
          </Alert>
        )}
        <Field label={t("posTx.colScanCode")} required>
          <Input
            type="text" value={d.code} required maxLength={30}
            onChange={(e) => { set({ code: e.target.value }); setScan(null); }}
            onBlur={() => { void lookUp(); }}
            onKeyDown={(e) => {
              if (e.key !== "Enter") return;
              e.preventDefault(); // a scanner's Enter, not Save
              void lookUp();
            }}
          />
        </Field>
        <Field label={t("pb.itemName")} required>
          <Input
            type="text" value={d.name} required maxLength={160}
            onChange={(e) => set({ name: e.target.value })}
          />
        </Field>
        <div className={styles.fieldGrid}>
          <Field label={t("dept.colDepartment")}>
            <Select
              value={d.departmentId}
              onChange={(e) => set({ departmentId: e.target.value })}
            >
              <option value="">{t("pb.noneOption")}</option>
              {departments.map((row) => (
                <option key={row.id} value={row.id}>{row.name}</option>
              ))}
            </Select>
          </Field>
          <Field label={t("inv.colVendor")}>
            <Select
              value={d.vendorId}
              onChange={(e) => set({ vendorId: e.target.value })}
            >
              <option value="">{t("pb.noneOption")}</option>
              {vendors.map((v) => (
                <option key={v.id} value={v.id}>{v.name}</option>
              ))}
            </Select>
          </Field>
          <MoneyInput
            label={t("posTx.colPrice")} required fullWidth
            value={d.price} onChange={(price) => set({ price })}
          />
          <MoneyInput
            label={t("item.costOfOne")} fullWidth
            value={d.cost} onChange={(cost) => set({ cost })}
          />
        </div>
        <ModalActions>
          <Button tone="secondary" onClick={onClose}>{t("common.cancel")}</Button>
          <Button type="submit" busy={busy}>{t("pb.addItemButton")}</Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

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
      <Field label={t("pb.vendorName")}>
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
          {existing ? t("common.saveChanges") : t("pb.addVendorButton")}
        </Button>
      </ModalActions>
    </form>
  );
}
