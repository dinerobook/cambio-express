import { useState, type FormEvent } from "react";

import {
  createItem, createVendor, lookupScanCode, updateItem, updateVendor,
  type PriceBookItem, type ScanLookup, type Vendor,
} from "../api/catalog";
import type { Department } from "../api/dayclose";
import { apiErrorMessage } from "../lib/api";
import {
  Alert, Button, Checkbox, Field, InfoTip, Input, Modal, ModalActions,
  MoneyInput, Select, useToast,
} from "./ui";
import styles from "./PriceBookForms.module.css";
import { t, useT } from "../i18n";

// The price book's two popups — add / edit an item and add / edit a
// vendor — shared by Retail → Price book and the purchase invoice
// form ("+ New vendor", "Add to price book" on an unknown scan), so
// the invoice never carries a second copy of either form.

/** A code scanned elsewhere (an invoice line) that the new item
 *  starts from: the code, what the shared lookup said about it and
 *  the vendor it came from. */
export interface ItemPrefill {
  code: string;
  scan: ScanLookup | null;
  vendorId?: number | null;
}

/** What a lookup fills in on an empty form: the code type and, for a
 *  code no item of this store has, the shared product's name / size. */
function fillFromScan(found: ScanLookup | null) {
  const product = found != null && found.item == null ? found.product : null;
  let format: string | null = null;
  if (found?.kind === "store" && found.note === "plu") format = "plu";
  else if (found?.kind === "gtin") format = "upc";
  return { format, name: product?.name ?? "", size: product?.size ?? "" };
}

// ── Item popup (add / edit one price-book item) ──────────────

export function ItemModal({
  open, existing, departments, vendors, prefill, onClose, onDone,
  onOpenExisting,
}: {
  open: boolean;
  existing: PriceBookItem | null;
  departments: Department[];
  vendors: Vendor[];
  /** A new item's starting code (ignored when editing). */
  prefill?: ItemPrefill | null;
  onClose: () => void;
  /** Saved: the item as the server now has it. */
  onDone: (item: PriceBookItem) => void;
  /** A scanned code the store already sells: open that item instead. */
  onOpenExisting: (item: PriceBookItem) => void;
}) {
  useT(); // re-render on a language switch
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={existing ? t("pb.editRow", { name: existing.name }) : t("pb.addItemTitle")}
    >
      {open && (
        // Keyed remount resets the form per open/target — prefill
        // via initializers, no state-sync effect needed.
        <ItemForm
          key={existing?.id ?? `new-${prefill?.code ?? ""}`}
          existing={existing}
          prefill={existing ? null : prefill ?? null}
          departments={departments}
          vendors={vendors}
          onClose={onClose}
          onDone={onDone}
          onOpenExisting={onOpenExisting}
        />
      )}
    </Modal>
  );
}

function ItemForm({
  existing, prefill, departments, vendors, onClose, onDone, onOpenExisting,
}: {
  existing: PriceBookItem | null;
  prefill: ItemPrefill | null;
  departments: Department[];
  vendors: Vendor[];
  onClose: () => void;
  onDone: (item: PriceBookItem) => void;
  onOpenExisting: (item: PriceBookItem) => void;
}) {
  useT(); // re-render on a language switch
  const toast = useToast();
  // A prefilled code was already looked up by the caller: start from
  // what that lookup said, as if it had been scanned here.
  const [initialFill] = useState(() => fillFromScan(prefill?.scan ?? null));
  const [posCode, setPosCode] = useState(existing?.pos_code ?? prefill?.code ?? "");
  const [posFormat, setPosFormat] = useState(
    existing?.pos_code_format ?? initialFill.format ?? "upc",
  );
  const [name, setName] = useState(existing?.name ?? initialFill.name);
  const [departmentId, setDepartmentId] = useState(
    existing?.department_id != null ? String(existing.department_id) : "",
  );
  const [vendorId, setVendorId] = useState(() => {
    const id = existing ? existing.vendor_id : prefill?.vendorId;
    return id != null ? String(id) : "";
  });
  // Money fields hold numbers: <MoneyInput> shows 0 as an empty box
  // and hands back 0 for one, so "" and 0 are the same value here.
  const [price, setPrice] = useState(existing?.price ?? 0);
  const [cost, setCost] = useState(existing?.cost ?? 0);
  const [taxable, setTaxable] = useState(existing?.is_taxable ?? true);
  // Item-editor parity (P2-5): vendor item #, size label, case
  // pack, EBT, margin helper.
  const [itemNumber, setItemNumber] = useState(existing?.item_number ?? "");
  const [size, setSize] = useState(existing?.size ?? initialFill.size);
  const [caseSize, setCaseSize] = useState(
    existing?.case_size != null ? String(existing.case_size) : "",
  );
  const [caseCost, setCaseCost] = useState(existing?.case_cost ?? 0);
  const [caseDiscount, setCaseDiscount] = useState(existing?.case_discount ?? 0);
  const [ebt, setEbt] = useState(existing?.is_ebt ?? false);
  const [marginGoal, setMarginGoal] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Scan lookup (new items only): what the typed / scanned code is —
  // an item this store already sells, or a product another store
  // named in the shared catalog (fills the empty name and size).
  const [scan, setScan] = useState<ScanLookup | null>(prefill?.scan ?? null);
  const [filled, setFilled] = useState(
    initialFill.name !== "" || initialFill.size !== "",
  );
  const [lookedUp, setLookedUp] = useState(prefill?.code ?? "");
  // What the lookup typed in, so a changed code takes it back out
  // (never anything the person typed themselves).
  const [autoFill, setAutoFill] = useState({
    name: initialFill.name, size: initialFill.size,
  });

  async function lookUp(code: string) {
    if (existing || !code || code === lookedUp) return;
    setLookedUp(code);
    try {
      const found = await lookupScanCode(code);
      setScan(found);
      const got = fillFromScan(found);
      if (got.format) setPosFormat(got.format);
      const fill = { name: "", size: "" };
      if (got.name && !name.trim()) { setName(got.name); fill.name = got.name; }
      if (got.size && !size.trim()) { setSize(got.size); fill.size = got.size; }
      setAutoFill(fill);
      setFilled(fill.name !== "" || fill.size !== "");
    } catch {
      // A failed lookup never blocks typing the item in by hand.
      setScan(null);
      setFilled(false);
    }
  }

  function codeChanged(next: string) {
    setPosCode(next);
    setScan(null);
    setFilled(false);
    setLookedUp("");
    if (autoFill.name && name === autoFill.name) setName("");
    if (autoFill.size && size === autoFill.size) setSize("");
    setAutoFill({ name: "", size: "" });
  }

  // Cronysoft-style Department → Sub Department cascade. The flat
  // department list carries parent_id; departmentId always holds
  // the LEAF that gets stored on the item (a sub-department when
  // one is picked, else the parent). Both selects derive from it.
  const parents = departments.filter((d) => d.parent_id == null);
  const currentDept = departments.find(
    (d) => String(d.id) === departmentId,
  );
  const parentSel =
    currentDept == null
      ? ""
      : String(currentDept.parent_id ?? currentDept.id);
  const subSel = currentDept?.parent_id != null ? departmentId : "";
  const subs = departments.filter(
    (d) => parentSel !== "" && d.parent_id === Number(parentSel),
  );

  // Derived numbers for the pricing helpers.
  const caseSizeNum = Number.parseInt(caseSize, 10) || 0;
  const unitFromCase =
    caseSizeNum > 0 && caseCost > 0
      ? Math.max(caseCost - caseDiscount, 0) / caseSizeNum
      : null;
  // No cost, no margin: "100%" on an item with no cost read as pure
  // profit (browser pass, 2026-12-17).
  const margin =
    price > 0 && cost > 0 ? ((price - cost) / price) * 100 : null;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    // React carries a popup's submit up to the page's own <form> (the
    // invoice form): stop it here so it never saves the invoice too.
    e.stopPropagation();
    setBusy(true);
    setError(null);
    try {
      const result = existing
        ? await updateItem(existing.id, {
          pos_code: posCode.trim(),
          pos_code_format: posFormat,
          name: name.trim(),
          // 0 clears an optional link (None = leave unchanged
          // server-side, so "" must map to the explicit clear).
          department_id: departmentId === "" ? 0 : Number(departmentId),
          vendor_id: vendorId === "" ? 0 : Number(vendorId),
          price,
          cost,
          is_taxable: taxable,
          item_number: itemNumber.trim(),
          size: size.trim(),
          // 0 clears the nullable case fields server-side.
          case_size: caseSizeNum > 0 ? caseSizeNum : 0,
          case_cost: caseCost > 0 ? caseCost : 0,
          case_discount: caseDiscount > 0 ? caseDiscount : 0,
          is_ebt: ebt,
        })
        : await createItem({
          pos_code: posCode.trim(),
          pos_code_format: posFormat,
          name: name.trim(),
          department_id: departmentId === "" ? null : Number(departmentId),
          vendor_id: vendorId === "" ? null : Number(vendorId),
          price,
          cost,
          is_taxable: taxable,
          item_number: itemNumber.trim(),
          size: size.trim(),
          case_size: caseSizeNum > 0 ? caseSizeNum : null,
          case_cost: caseCost > 0 ? caseCost : null,
          case_discount: caseDiscount > 0 ? caseDiscount : null,
          is_ebt: ebt,
        });
      toast({
        message: t(existing ? "pb.itemSaved" : "pb.itemAdded", { name: result.item.name }),
        tone: "success",
      });
      onDone(result.item);
    } catch (err) {
      setError(apiErrorMessage(err, t("pb.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  const shared = scan?.item == null ? scan?.product ?? null : null;
  const scanHint = filled
    ? t("pb.scanFilled")
    : shared && shared.name !== name.trim()
      ? (
        <>
          {t("pb.scanShared", { name: shared.name })}{" "}
          <Button
            type="button" tone="secondary" size="sm"
            onClick={() => {
              setName(shared.name);
              setFilled(true);
              setAutoFill((a) => ({ ...a, name: shared.name }));
            }}
          >
            {t("pb.scanUse")}
          </Button>
        </>
      )
      : undefined;

  return (
    <form onSubmit={onSubmit} className="ds-form">
      {error && <Alert tone="error">{error}</Alert>}
      {scan?.item && (
        <Alert tone="warning">
          {t("pb.scanExists", { name: scan.item.name, code: scan.item.pos_code })}{" "}
          <Button
            type="button" tone="secondary" size="sm"
            onClick={() => { if (scan.item) onOpenExisting(scan.item); }}
          >
            {t("pb.scanEdit")}
          </Button>
        </Alert>
      )}
      <div className={styles.fieldGrid}>
        <Field
          label={
            <>
              {t("posTx.colScanCode")}
              <InfoTip text={t("pb.scanTip")} />
            </>
          }
          hint={scanHint}
        >
          <Input
            type="text" value={posCode} required maxLength={30}
            onChange={(e) => codeChanged(e.target.value)}
            onBlur={() => { void lookUp(posCode.trim()); }}
            onKeyDown={(e) => {
              // A barcode scanner ends with Enter: look the code up and
              // move on to the name instead of submitting the form.
              if (e.key !== "Enter" || existing) return;
              e.preventDefault();
              const form = e.currentTarget.form;
              void lookUp(posCode.trim());
              const next = form?.elements.namedItem("item-name");
              if (next instanceof HTMLInputElement) next.focus();
            }}
          />
        </Field>
        <Field label={t("pb.codeType")}>
          <Select
            value={posFormat}
            onChange={(e) => setPosFormat(e.target.value)}
          >
            <option value="upc">{t("pb.upc")}</option>
            <option value="plu">{t("pb.plu")}</option>
          </Select>
        </Field>
      </div>
      <Field label={t("pb.itemName")}>
        <Input
          type="text" name="item-name" value={name} required maxLength={160}
          onChange={(e) => setName(e.target.value)}
        />
      </Field>
      <div className={styles.fieldGrid}>
        <Field label={t("pb.deptOptional")}>
          <Select
            value={parentSel}
            onChange={(e) => setDepartmentId(e.target.value)}
          >
            <option value="">{t("pb.noneOption")}</option>
            {parents.map((d) => (
              <option key={d.id} value={d.id}>{d.name}</option>
            ))}
          </Select>
        </Field>
        <Field label={t("pb.subDept")}>
          <Select
            value={subSel}
            disabled={subs.length === 0}
            onChange={(e) =>
              setDepartmentId(e.target.value || parentSel)
            }
          >
            <option value="">
              {subs.length === 0 ? "—" : t("pb.noneOption")}
            </option>
            {subs.map((d) => (
              <option key={d.id} value={d.id}>{d.name}</option>
            ))}
          </Select>
        </Field>
        <Field label={t("pb.vendorOptional")}>
          <Select
            value={vendorId}
            onChange={(e) => setVendorId(e.target.value)}
          >
            <option value="">{t("pb.noneOption")}</option>
            {vendors.map((v) => (
              <option key={v.id} value={v.id}>{v.name}</option>
            ))}
          </Select>
        </Field>
        <Field label={t("pb.salesTax")}>
          <Checkbox checked={taxable} onChange={setTaxable}>
            {t("pb.taxable")}
          </Checkbox>
        </Field>
        <Field label={t("pb.itemNumber")}>
          <Input
            type="text" value={itemNumber} maxLength={40}
            placeholder={t("pb.itemNumberPlaceholder")}
            onChange={(e) => setItemNumber(e.target.value)}
          />
        </Field>
        <Field label={t("pb.size")}>
          <Input
            type="text" value={size} maxLength={40}
            placeholder={t("pb.sizePlaceholder")}
            onChange={(e) => setSize(e.target.value)}
          />
        </Field>
        <Field label={t("pb.caseSize")}>
          <Input
            type="number" min={0} step="1" value={caseSize}
            placeholder={t("pb.caseSizePlaceholder")}
            onChange={(e) => setCaseSize(e.target.value)}
          />
        </Field>
        {/* Money fields carry their own label + hint: <MoneyInput> is
            a <label> itself, so it never sits inside a <Field>. */}
        <MoneyInput
          label={t("pb.caseCost")}
          hint={
            unitFromCase != null
              ? t("pb.unitFromCase", { amount: `$${unitFromCase.toFixed(4)}` })
              : undefined
          }
          value={caseCost} onChange={setCaseCost} fullWidth
        />
        <MoneyInput
          label={t("pb.caseDiscount")}
          value={caseDiscount} onChange={setCaseDiscount} fullWidth
        />
        <div className={styles.moneyWithAction}>
          <MoneyInput
            label={t("pb.unitCost")}
            hint={
              unitFromCase != null && cost === 0
                ? t("pb.unitEmpty")
                : undefined
            }
            value={cost} onChange={setCost} fullWidth
            style={{ flex: 1, minWidth: 0 }}
          />
          {unitFromCase != null && (
            <Button
              type="button" tone="secondary" size="sm"
              onClick={() => setCost(Number(unitFromCase.toFixed(2)))}
            >
              {t("pb.useCase")}
            </Button>
          )}
        </div>
        <MoneyInput
          label={t("pb.retail")}
          hint={
            margin != null
              ? t("pb.margin", { pct: margin.toFixed(2) })
              : price > 0 ? t("pb.marginNeedsCost") : undefined
          }
          value={price} onChange={setPrice} required fullWidth
        />
        <Field
          label={t("pb.marginGoal")}
          hint={t("pb.marginHint")}
        >
          <div className="ds-input-row">
            <Input
              type="number" min={0} max={99} step="0.01"
              value={marginGoal}
              placeholder={t("pb.marginPlaceholder")}
              onChange={(e) => setMarginGoal(e.target.value)}
            />
            <Button
              type="button" tone="secondary" size="sm"
              disabled={
                cost <= 0
                || !(Number.parseFloat(marginGoal) > 0)
                || Number.parseFloat(marginGoal) >= 100
              }
              onClick={() => {
                const g = Number.parseFloat(marginGoal);
                setPrice(Number((cost / (1 - g / 100)).toFixed(2)));
              }}
            >
              {t("pb.apply")}
            </Button>
          </div>
        </Field>
      </div>
      <Checkbox checked={ebt} onChange={setEbt}>
        {t("pb.ebt")}
      </Checkbox>
      <ModalActions>
        <Button tone="secondary" type="button" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" busy={busy} disabled={busy}>
          {existing ? t("common.saveChanges") : t("pb.addItemButton")}
        </Button>
      </ModalActions>
    </form>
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
    // (see ItemForm).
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
