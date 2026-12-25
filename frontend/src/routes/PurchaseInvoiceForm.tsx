import { useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import { useSessionStatus } from "../api/account";
import {
  createInvoice, lookupScanCode, updateInvoice, useInvoice,
  useVendors,
  type InvoiceDetail, type InvoiceWrite, type PriceBookItem, type ScanLookup,
  type Vendor,
} from "../api/catalog";
import { useDepartments } from "../api/dayclose";
import { apiErrorMessage } from "../lib/api";
import { fmtMoney2 } from "../lib/formatters";
import { hasPermission } from "../lib/permissions";
import {
  Alert, Button, Card, Checkbox, DateInput, ErrorState, Field, FormActions,
  InfoTip, Input, Loading, MoneyInput, PageHeader, PageShell, Section,
  Select, Textarea, useToast,
} from "../components/ui";
import {
  ItemModal, VendorModal, type ItemPrefill,
} from "../components/PriceBookForms";
import { useDirtyBaseline, useUnsavedGuard } from "../lib/useUnsavedGuard";
import styles from "./PurchaseInvoices.module.css";
import { todayIso } from "../lib/datetime";
import { PageCrumbs } from "../components/PageCrumbs";
import { tn, useT } from "../i18n";

// /app/purchase-invoices/new + /purchase-invoices/:id — key one
// vendor invoice, optionally line-by-line. Lines resolve to
// price-book items by scan code (type or scan the code, blur to
// look it up — the same lookup the Price book uses) so "update price
// book costs" can flow the invoice's unit costs back into the
// catalog. A vendor or an item the store has not set up yet is added
// from here, in the Price book's own popups.

interface LineDraft {
  itemId: number | null;
  itemName: string;
  code: string;
  codeStatus: "" | "ok" | "missing";
  /** The code its item was found by. */
  linkedCode: string;
  description: string;
  quantity: string;
  unitCost: string;
  lineTotal: string;   // "" = derive from qty × cost
}

const EMPTY_LINE: LineDraft = {
  itemId: null, itemName: "", code: "", codeStatus: "", linkedCode: "",
  description: "", quantity: "1", unitCost: "", lineTotal: "",
};

/** The vendor picker's "+ New vendor" choice (never a vendor id). */
const NEW_VENDOR = "new";

/** A typed amount back into the line's draft string. An empty box
 *  (0) is "" so a blank line total keeps meaning "derive it" —
 *  `line_total: null` on the wire — exactly as before the field was
 *  a <MoneyInput>. */
function moneyDraft(n: number): string {
  return n === 0 ? "" : String(n);
}

/** A saved line back into the editor. The server stores every line's
 *  total, derived or keyed; a total that is just quantity × unit cost
 *  loads as "derive it" again, so changing the quantity or the cost
 *  moves it (it used to come back as a keyed amount and froze). The
 *  half-cent slack covers the server rounding half to even. */
function lineFromDetail(line: InvoiceDetail["lines"][number]): LineDraft {
  const derivedCents = line.quantity * Math.round(line.unit_cost * 100);
  const keyed = Math.abs(Math.round(line.line_total * 100) - derivedCents) > 0.5;
  return {
    itemId: line.item_id,
    itemName: line.item_name,
    code: line.item_pos_code,
    codeStatus: line.item_id != null ? "ok" : "",
    linkedCode: line.item_id != null ? line.item_pos_code : "",
    description: line.description,
    quantity: String(line.quantity),
    unitCost: String(line.unit_cost),
    lineTotal: keyed ? String(line.line_total) : "",
  };
}

/** Each line in whole cents, as the server stores it: adding the
 *  fractions first made the invoice a cent off its own lines. */
function lineAmount(line: LineDraft): number {
  const keyed = Number.parseFloat(line.lineTotal);
  if (!Number.isNaN(keyed)) return Math.round(keyed * 100) / 100;
  const qty = Number.parseFloat(line.quantity) || 0;
  const cost = Number.parseFloat(line.unitCost) || 0;
  return Math.round(qty * Math.round(cost * 100)) / 100;
}

export default function PurchaseInvoiceForm() {
  const params = useParams();
  const id = params.id != null ? Number(params.id) : null;
  const existing = useInvoice(id);
  const t = useT();

  if (id != null && existing.isLoading) {
    return (
      <PageShell maxWidth="64rem">
        <Loading />
      </PageShell>
    );
  }
  // A later refresh that failed takes no half-keyed invoice away.
  if (id != null && !existing.data) {
    return (
      <PageShell maxWidth="64rem">
        <ErrorState
          message={t("invForm.loadFailed")}
          onRetry={() => { void existing.refetch(); }}
        />
      </PageShell>
    );
  }
  return (
    <InvoiceForm
      key={id ?? "new"}
      invoiceId={id}
      existing={existing.data?.invoice ?? null}
    />
  );
}

function InvoiceForm({
  invoiceId, existing,
}: {
  invoiceId: number | null;
  existing: InvoiceDetail | null;
}) {
  const t = useT();
  const vendors = useVendors();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  // Vendors and items are the price book's: adding one from here
  // needs its Edit right, the same as on the Price book page.
  const canAddToCatalog = hasPermission("catalog", "update");

  const [vendorId, setVendorId] = useState(
    existing != null ? String(existing.vendor_id) : "",
  );
  const [number, setNumber] = useState(existing?.invoice_number ?? "");
  const [invoiceDate, setInvoiceDate] = useState(
    existing?.invoice_date ?? todayIso(),
  );
  const [dueDate, setDueDate] = useState(existing?.due_date ?? "");
  const [subtotal, setSubtotal] = useState(existing?.subtotal ?? 0);
  // Until someone types a subtotal it follows the lines' total, so an
  // invoice keyed line by line needs no sum done by hand. A saved one
  // that is the lines' total was not typed: it goes on following them.
  // Emptied to be typed again: the lines' total comes back only when
  // the cursor leaves the box.
  const [emptying, setEmptying] = useState(false);
  const [subtotalTyped, setSubtotalTyped] = useState(
    existing != null && existing.subtotal !== 0
    && Math.round(existing.subtotal * 100) !== Math.round(
      existing.lines.reduce((sum, l) => sum + l.line_total, 0) * 100,
    ),
  );
  const [tax, setTax] = useState(existing?.tax ?? 0);
  const [other, setOther] = useState(existing?.other ?? 0);
  const [status, setStatus] = useState(existing?.status ?? "open");
  const [paidOn, setPaidOn] = useState(existing?.paid_on ?? "");
  const [fromRegister, setFromRegister] = useState(existing?.paid_from_register ?? false);
  const [notes, setNotes] = useState(existing?.notes ?? "");
  const [lines, setLines] = useState<LineDraft[]>(
    existing != null ? existing.lines.map(lineFromDetail) : [],
  );
  const [updateCosts, setUpdateCosts] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The popups: a new vendor, and a new price-book item for a line
  // whose scanned code the price book does not have yet.
  const [addingVendor, setAddingVendor] = useState(false);
  const [addingItem, setAddingItem] = useState<
    { index: number; prefill: ItemPrefill } | null
  >(null);
  // What the lookup said about each "missing" code, so the new item
  // starts from the shared catalog's name and size.
  const [scans, setScans] = useState<Record<string, ScanLookup>>({});

  const features = useSessionStatus().data?.features;
  const dailyBook = features === undefined || features.includes("module_day_close");
  // Money out of the register is money paid.
  function tickFromRegister(on: boolean) {
    setFromRegister(on);
    if (on && status !== "paid") {
      setStatus("paid");
      if (!paidOn) setPaidOn(invoiceDate || todayIso());
    }
  }

  // The lines that are saved: an empty row is none.
  const used = lines.filter((line) =>
    line.itemId != null || line.description.trim()
    || Number.parseFloat(line.unitCost) > 0
    // A line keyed with only its printed total is a line too.
    || Number.parseFloat(line.lineTotal) > 0);
  const linesTotal = used.reduce((sum, line) => sum + lineAmount(line), 0);
  const effectiveSubtotal = subtotalTyped && (subtotal !== 0 || emptying)
    ? subtotal
    : Math.round(linesTotal * 100) / 100;
  const { dirty } = useDirtyBaseline({
    vendorId, number, invoiceDate, dueDate, subtotal, tax, other,
    status, paidOn, fromRegister, notes, lines, updateCosts,
  });
  const guard = useUnsavedGuard(dirty && !busy, {
    message: t("invForm.unsaved"),
  });

  function patchLine(index: number, patch: Partial<LineDraft>) {
    setLines((prev) =>
      prev.map((line, i) => (i === index ? { ...line, ...patch } : line)),
    );
  }

  function linkItem(index: number, item: PriceBookItem) {
    setLines((prev) =>
      prev.map((line, i) =>
        i === index
          ? {
              ...line,
              itemId: item.id,
              itemName: item.name,
              code: item.pos_code,
              codeStatus: "ok",
              linkedCode: item.pos_code,
              description: line.description || item.name,
            }
          : line,
      ),
    );
  }

  async function resolveCode(index: number, code: string) {
    const trimmed = code.trim();
    // An empty box looks nothing up and never drops a line's link:
    // it is how a linked line used to lose its item on a stray blur.
    if (!trimmed) return;
    const failure = t("invForm.lookupFailed");
    try {
      const found = await lookupScanCode(trimmed);
      setError((was) => (was === failure ? null : was));
      if (found.item != null) {
        linkItem(index, found.item);
        return;
      }
      setScans((prev) => ({ ...prev, [trimmed]: found }));
      patchLine(index, { itemId: null, itemName: "", codeStatus: "missing", linkedCode: "" });
    } catch {
      // Not looked up (no connection). Another code is another item:
      // the line never keeps the one before it.
      if (lines[index]?.linkedCode !== trimmed) {
        patchLine(index, { itemId: null, itemName: "", codeStatus: "", linkedCode: "" });
      }
      setError(failure);
    }
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (used.some((line) => !(Number.parseFloat(line.quantity) > 0))) {
      setError(t("invForm.quantityNeeded"));
      return;
    }
    setBusy(true);
    setError(null);
    const body: InvoiceWrite = {
      vendor_id: Number(vendorId),
      invoice_number: number.trim(),
      invoice_date: invoiceDate,
      due_date: dueDate || null,
      ...(invoiceId != null && !dueDate ? { clear_due_date: true } : {}),
      // Saved with Enter from an emptied box: the lines' total.
      subtotal: effectiveSubtotal || Math.round(linesTotal * 100) / 100,
      tax,
      other,
      status,
      paid_on: status === "paid" && paidOn ? paidOn : null,
      paid_from_register: fromRegister,
      notes: notes.trim(),
      update_item_costs: updateCosts,
      lines: used.map((line) => ({
        item_id: line.itemId,
        description: line.description.trim(),
        quantity: Number.parseFloat(line.quantity),
        unit_cost: Number.parseFloat(line.unitCost) || 0,
        line_total: line.lineTotal.trim() === ""
          ? null : Number.parseFloat(line.lineTotal) || 0,
      })),
    };
    try {
      const result = invoiceId == null
        ? await createInvoice(body)
        : await updateInvoice(invoiceId, body);
      void qc.invalidateQueries({ queryKey: ["catalog"] });
      // The invoice is a cost on the Retail P&L.
      void qc.invalidateQueries({ queryKey: ["retail-pl"] });
      toast({
        message: result.items_cost_updated > 0
          ? tn("invForm.savedCosts", result.items_cost_updated)
          : t("invForm.saved"),
        tone: "success",
      });
      guard.proceed(() => navigate("/purchase-invoices"));
    } catch (err) {
      setError(apiErrorMessage(err, t("invForm.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <PageShell maxWidth="64rem">
      <PageCrumbs current={invoiceId == null ? t("invForm.newCrumb") : t("invForm.editTitle")} />
      <PageHeader
        title={invoiceId == null ? t("invForm.newTitle") : t("invForm.editTitle")}
        tip={t("invForm.subtitle")}
      />
      {/* `ds-form` stacks the invoice and line-item cards with the
          kit's form gap; without it the two cards touched. */}
      <form onSubmit={onSubmit} className="ds-form">
        <Card>
          <Section title={t("invForm.invoice")}>
            {error && <Alert tone="error">{error}</Alert>}
            {vendors.isError && (
              <ErrorState
                message={t("invForm.vendorsFailed")}
                onRetry={() => { void vendors.refetch(); }}
              />
            )}
            <div className={styles.formGrid}>
              <Field label={t("inv.colVendor")}>
                <Select
                  value={vendorId} required
                  onChange={(e) => {
                    if (e.target.value === NEW_VENDOR) setAddingVendor(true);
                    else setVendorId(e.target.value);
                  }}
                >
                  <option value="" disabled>{t("invForm.pickVendor")}</option>
                  {/* The invoice's own vendor, also when it is no
                      longer in the list (deleted since). */}
                  {existing != null && !(vendors.data?.vendors ?? []).some(
                    (v) => v.id === existing.vendor_id,
                  ) && (
                    <option value={existing.vendor_id}>{existing.vendor_name}</option>
                  )}
                  {(vendors.data?.vendors ?? []).map((v) => (
                    <option key={v.id} value={v.id}>{v.name}</option>
                  ))}
                  {canAddToCatalog && (
                    <option value={NEW_VENDOR}>{t("invForm.newVendor")}</option>
                  )}
                </Select>
              </Field>
              <Field label={t("inv.colNumber")}>
                <Input
                  type="text" value={number} required maxLength={60}
                  onChange={(e) => setNumber(e.target.value)}
                />
              </Field>
              <Field label={t("invForm.invoiceDate")}>
                <DateInput
                  value={invoiceDate} required
                  onChange={(e) => setInvoiceDate(e.target.value)}
                />
              </Field>
              <Field label={t("invForm.dueDate")}>
                <DateInput
                  value={dueDate}
                  onChange={(e) => setDueDate(e.target.value)}
                />
              </Field>
              <div
                onBlur={() => {
                  setEmptying(false);
                  if (subtotal === 0) setSubtotalTyped(false);
                }}
              >
                <MoneyInput
                  label={t("invForm.subtotal")} value={effectiveSubtotal}
                  hint={!subtotalTyped && lines.length > 0
                    ? t("invForm.subtotalFromLines") : undefined}
                  onChange={(n) => {
                    setSubtotal(n);
                    setSubtotalTyped(true);
                    setEmptying(n === 0);
                  }}
                  fullWidth
                />
              </div>
              <MoneyInput label={t("invForm.tax")} value={tax} onChange={setTax} fullWidth />
              <MoneyInput
                label={
                  <>
                    {t("invForm.other")}
                    <InfoTip text={t("invForm.otherTip")} />
                  </>
                }
                value={other} onChange={setOther} fullWidth
              />
              <Field label={t("common.status")}>
                <Select
                  value={status}
                  onChange={(e) => {
                    setStatus(e.target.value);
                    if (e.target.value === "paid") {
                      if (!paidOn) setPaidOn(todayIso());
                    } else {
                      // Not paid yet: it did not come out of the register.
                      setFromRegister(false);
                    }
                  }}
                >
                  <option value="open">{t("inv.open")}</option>
                  <option value="paid">{t("inv.paid")}</option>
                </Select>
              </Field>
              {status === "paid" && (
                <Field label={t("invForm.paidOn")}>
                  <DateInput
                    value={paidOn} required
                    onChange={(e) => setPaidOn(e.target.value)}
                  />
                </Field>
              )}
            </div>
            {/* The register's payouts already hold that money (the Daily
                book's Purchases): the Retail P&L counts it once. A store
                without the Daily book has neither. */}
            {dailyBook && (
              <Checkbox checked={fromRegister} onChange={tickFromRegister}>
                {t("invForm.fromRegister")}
                <InfoTip text={t("invForm.fromRegisterTip")} />
              </Checkbox>
            )}
            <Field label={t("invForm.notes")}>
              <Textarea
                value={notes} maxLength={500} rows={2}
                onChange={(e) => setNotes(e.target.value)}
              />
            </Field>
          </Section>
        </Card>
        <Card>
          <Section
            title={t("invForm.lines")}
            tip={t("invForm.linesHelp")}
            actions={
              <Button
                size="sm" tone="secondary" type="button"
                onClick={() => setLines((prev) => [...prev, EMPTY_LINE])}
              >
                {t("invForm.addLine")}
              </Button>
            }
          >
            {lines.map((line, i) => (
              // Every line labels its boxes, so a phone (where a line
              // wraps onto two columns) says which box is which; on a
              // wide screen the first line's labels head the columns
              // and the rest are kept for screen readers only.
              <div key={i} className={styles.lineRow}>
                <Field
                  label={t("invForm.scanCode")}
                  hint={
                    line.codeStatus === "ok"
                      ? (line.itemName || t("invForm.linked"))
                      : line.codeStatus === "missing"
                        ? (
                          <>
                            {t("invForm.noItem")}
                            {canAddToCatalog && line.code.trim() && (
                              <>
                                {" "}
                                <Button
                                  type="button" tone="secondary" size="sm"
                                  onClick={() => setAddingItem({
                                    index: i,
                                    prefill: {
                                      code: line.code.trim(),
                                      scan: scans[line.code.trim()] ?? null,
                                      vendorId: vendorId && vendorId !== NEW_VENDOR
                                        ? Number(vendorId) : null,
                                    },
                                  })}
                                >
                                  {t("invForm.addToPriceBook")}
                                </Button>
                              </>
                            )}
                          </>
                        )
                        : undefined
                  }
                >
                  <Input
                    type="text" value={line.code} maxLength={30}
                    placeholder={t("invForm.optional")}
                    onChange={(e) => patchLine(i, { code: e.target.value })}
                    onBlur={(e) => { void resolveCode(i, e.target.value); }}
                    onKeyDown={(e) => {
                      // A barcode scanner ends with Enter: look the
                      // code up instead of saving a half-keyed invoice.
                      if (e.key !== "Enter") return;
                      e.preventDefault();
                      void resolveCode(i, e.currentTarget.value);
                    }}
                  />
                </Field>
                <Field label={t("invForm.description")}>
                  <Input
                    type="text" value={line.description} maxLength={160}
                    onChange={(e) =>
                      patchLine(i, { description: e.target.value })
                    }
                  />
                </Field>
                <Field label={t("invForm.qty")}>
                  <Input
                    type="number" min={0} step="any" value={line.quantity}
                    onChange={(e) =>
                      patchLine(i, { quantity: e.target.value })
                    }
                  />
                </Field>
                <MoneyInput
                  label={t("invForm.unitCost")}
                  aria-label={t("invForm.lineUnitCost", { n: i + 1 })}
                  value={Number.parseFloat(line.unitCost) || 0}
                  onChange={(n) => patchLine(i, { unitCost: moneyDraft(n) })}
                  fullWidth
                />
                <MoneyInput
                  label={t("invForm.lineTotal")}
                  aria-label={t("invForm.lineTotalOf", { n: i + 1 })}
                  value={Number.parseFloat(line.lineTotal) || 0}
                  placeholder={t("invForm.auto")}
                  onChange={(n) => patchLine(i, { lineTotal: moneyDraft(n) })}
                  fullWidth
                />
                <Field label={i === 0 ? " " : ""}>
                  <Button
                    size="sm" tone="danger" type="button"
                    onClick={() =>
                      setLines((prev) => prev.filter((_, j) => j !== i))
                    }
                  >
                    {t("invForm.remove")}
                  </Button>
                </Field>
              </div>
            ))}
            <div className={styles.totalsRow}>
              {lines.length > 0 && (
                <span>
                  <span className={styles.totalLabel}>{t("invForm.linesTotal")} </span>
                  {fmtMoney2(linesTotal)}
                </span>
              )}
              <span>
                <span className={styles.totalLabel}>{t("invForm.invoiceTotal")} </span>
                {fmtMoney2(effectiveSubtotal + tax + other)}
              </span>
            </div>
            <Checkbox
              checked={updateCosts}
              onChange={(next) => setUpdateCosts(next)}
            >
              {t("invForm.updateCosts")}
            </Checkbox>
          </Section>
        </Card>
        <FormActions guard={guard}>
          <Button
            tone="secondary" type="button"
            onClick={() => guard.confirmLeave(() => navigate("/purchase-invoices"))}
          >
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy}>
            {invoiceId == null ? t("invForm.add") : t("common.saveChanges")}
          </Button>
        </FormActions>
      </form>
      <VendorModal
        open={addingVendor}
        existing={null}
        onClose={() => setAddingVendor(false)}
        onDone={(vendor: Vendor) => {
          setAddingVendor(false);
          setVendorId(String(vendor.id));
          void qc.invalidateQueries({ queryKey: ["catalog", "vendors"] });
        }}
      />
      {addingItem != null && (
        <NewItemPopup
          prefill={addingItem.prefill}
          vendors={vendors.data?.vendors ?? []}
          onClose={() => setAddingItem(null)}
          onDone={(item) => {
            linkItem(addingItem.index, item);
            setAddingItem(null);
            void qc.invalidateQueries({ queryKey: ["catalog", "items"] });
          }}
        />
      )}
    </PageShell>
  );
}

/** The Price book's Add item popup for an invoice line's unknown
 *  code. Mounted only while open, so the departments list is read
 *  only when someone adds an item. A code another item already has
 *  ("Edit it" in the popup) simply links that item to the line. */
function NewItemPopup({
  prefill, vendors, onClose, onDone,
}: {
  prefill: ItemPrefill;
  vendors: Vendor[];
  onClose: () => void;
  onDone: (item: PriceBookItem) => void;
}) {
  const departments = useDepartments();
  return (
    <ItemModal
      open
      existing={null}
      prefill={prefill}
      departments={departments.data?.departments ?? []}
      vendors={vendors}
      onClose={onClose}
      onDone={onDone}
      onOpenExisting={onDone}
    />
  );
}
