import { useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import { useSessionStatus } from "../api/account";
import {
  countQuestion, createInvoice, purchasesChanged, updateInvoice,
  useInvoice, useVendors,
  type InvoiceDetail, type InvoiceWrite, type Vendor,
} from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import { fmtMoney2 } from "../lib/formatters";
import {
  isUsed, lineAmount, lineBody, lineFromDetail, lineProblem, type LineDraft,
} from "../lib/invoiceLines";
import { hasPermission } from "../lib/permissions";
import {
  Alert, Button, Card, Checkbox, DateInput, ErrorState, Field, FormActions,
  InfoTip, Input, Loading, Modal, ModalActions, MoneyInput, PageHeader,
  PageShell, Section, Select, Textarea, useToast,
} from "../components/ui";
import { InvoiceLines } from "../components/InvoiceLines";
import { VendorModal } from "../components/PriceBookForms";
import { useDirtyBaseline, useUnsavedGuard } from "../lib/useUnsavedGuard";
import styles from "./PurchaseInvoices.module.css";
import { formatDate, todayIso } from "../lib/datetime";
import { PageCrumbs } from "../components/PageCrumbs";
import { tn, useT } from "../i18n";

// /app/purchase-invoices/new + /purchase-invoices/:id: one vendor
// invoice as it is printed, with its lines (components/InvoiceLines).
// Every item on it costs what the invoice says from its date on; a
// price that no longer earns enough goes to Price book → Prices to
// check, where the person is taken after saving. A vendor the store
// has not set up yet is added from here.

/** The vendor picker's "+ New vendor" choice (never a vendor id). */
const NEW_VENDOR = "new";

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
      existing.lines.reduce(
        (sum, l) => sum + (l.is_return ? -l.line_total : l.line_total), 0,
      ) * 100,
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
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Save was pressed with something missing on a line.
  const [checked, setChecked] = useState(false);
  // A scan is on its way, or put nothing on the invoice yet.
  const [scanWaiting, setScanWaiting] = useState(false);
  // An item counted on the invoice's own date: asked before it saves.
  const [counted, setCounted] = useState<ReturnType<typeof countQuestion>>(null);
  const [addingVendor, setAddingVendor] = useState(false);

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
  const used = lines.filter(isUsed);
  const linesTotal = used.reduce((sum, line) => sum + lineAmount(line), 0);
  const effectiveSubtotal = subtotalTyped && (subtotal !== 0 || emptying)
    ? subtotal
    : Math.round(linesTotal * 100) / 100;
  const { dirty } = useDirtyBaseline({
    vendorId, number, invoiceDate, dueDate, subtotal, tax, other,
    status, paidOn, fromRegister, notes, lines,
  });
  const guard = useUnsavedGuard(dirty && !busy, {
    message: t("invForm.unsaved"),
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (used.some(lineProblem)) {
      setChecked(true);
      setError(t("invForm.lineMissing"));
      return;
    }
    if (scanWaiting) {
      setError(t("invForm.scanWaiting"));
      return;
    }
    // Enter in the number box, before anything of the paper was typed.
    if (used.length === 0 && !effectiveSubtotal && !tax && !other) {
      setError(t("invForm.nothingYet"));
      return;
    }
    void save();
  }

  /** `cameAfter`: the answer about goods counted on this day. */
  async function save(cameAfter?: boolean) {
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
      ...(cameAfter == null ? {} : { came_after_count: cameAfter }),
      lines: used.map(lineBody),
    };
    try {
      const result = invoiceId == null
        ? await createInvoice(body)
        : await updateInvoice(invoiceId, body);
      purchasesChanged(qc);
      setCounted(null);
      const checks = hasPermission("catalog", "update")
        ? result.prices_to_check : 0;
      toast({
        message: checks > 0 ? tn("invForm.savedChecks", checks)
          : result.items_cost_updated > 0
            ? tn("invForm.savedCosts", result.items_cost_updated)
            : t("invForm.saved"),
        tone: "success",
      });
      guard.proceed(() => navigate(
        checks > 0 ? "/price-book?tab=checks" : "/purchase-invoices",
      ));
    } catch (err) {
      const asked = countQuestion(err);
      setCounted(asked);
      if (asked == null) setError(apiErrorMessage(err, t("invForm.saveFailed")));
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
      {/* The order of the paper: who, what, how much. */}
      <form onSubmit={onSubmit} className="ds-form ds-form--roomy">
        <Card>
          <Section title={t("invForm.invoice")}>
            {vendors.isError && (
              <ErrorState
                message={t("invForm.vendorsFailed")}
                onRetry={() => { void vendors.refetch(); }}
              />
            )}
            <div className={styles.formGrid}>
              <Field label={t("inv.colVendor")} required>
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
              <Field label={t("inv.colNumber")} required>
                <Input
                  type="text" value={number} required maxLength={60}
                  onChange={(e) => setNumber(e.target.value)}
                />
              </Field>
              <Field label={t("invForm.invoiceDate")} required>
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
            </div>
          </Section>
        </Card>
        <Card>
          <Section
            title={t("invForm.lines")}
            tip={t("invForm.linesHelp")}
          >
            <InvoiceLines
              lines={lines} setLines={setLines} checked={checked}
              onWaiting={setScanWaiting}
              vendorId={vendorId ? Number(vendorId) : null}
            />
          </Section>
        </Card>
        <Card>
          <Section title={t("invForm.totals")}>
            <div className={styles.formGrid}>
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
                  allowNegative
                  onChange={(n) => {
                    setSubtotal(n);
                    setSubtotalTyped(true);
                    setEmptying(n === 0);
                  }}
                  fullWidth
                />
              </div>
              <MoneyInput
                label={t("invForm.tax")} value={tax} onChange={setTax}
                allowNegative fullWidth
              />
              <MoneyInput
                label={
                  <>
                    {t("invForm.other")}
                    <InfoTip text={t("invForm.otherTip")} />
                  </>
                }
                value={other} onChange={setOther} allowNegative fullWidth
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
            <div className={styles.totalsRow}>
              {lines.length > 0 && (
                <span>
                  <span className={styles.totalLabel}>{t("invForm.linesTotal")} </span>
                  {fmtMoney2(linesTotal)}
                </span>
              )}
              <strong className={styles.total}>
                {t("invForm.invoiceTotal")}{" "}
                {fmtMoney2(effectiveSubtotal + tax + other)}
              </strong>
            </div>
          </Section>
        </Card>
        {error && <Alert tone="error">{error}</Alert>}
        <FormActions guard={guard} sticky>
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
      <Modal
        open={counted != null} disabled={busy} size="sm"
        title={t("invForm.countedTitle")} onClose={() => setCounted(null)}
        actions={(
          <ModalActions>
            <Button
              tone="secondary" disabled={busy}
              onClick={() => { void save(false); }}
            >
              {t("invForm.countedBefore")}
            </Button>
            <Button disabled={busy} onClick={() => { void save(true); }}>
              {t("invForm.countedAfter")}
            </Button>
          </ModalActions>
        )}
      >
        <p className={styles.payAmount}>
          {t("invForm.countedBody", {
            name: counted?.more
              ? t("invForm.countedMore", { name: counted.item, count: counted.more })
              : counted?.item ?? "",
            date: formatDate(invoiceDate),
          })}
        </p>
      </Modal>
    </PageShell>
  );
}
