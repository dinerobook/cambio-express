import { useCallback, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  countQuestion, createInvoice, purchasesChanged, refusedBox,
  sameInvoiceQuestion, updateInvoice, useInvoice, useVendors,
  type InvoiceDetail, type InvoiceWrite, type Vendor,
} from "../api/catalog";
import { useDepartments } from "../api/dayclose";
import { InvoiceBar } from "../components/InvoiceBar";
import { InvoiceLines, type Checked } from "../components/InvoiceLines";
import type { Waiting } from "../components/InvoiceScan";
import { PageCrumbs } from "../components/PageCrumbs";
import { PaymentFields } from "../components/PaymentFields";
import { VendorModal } from "../components/PriceBookForms";
import {
  Alert, Button, Card, DateInput, ErrorState, Field, FormActions, Input,
  Loading, Modal, ModalActions, MoneyInput, PageHeader, PageShell, Pill,
  Select, Textarea, useToast,
} from "../components/ui";
import { apiErrorMessage } from "../lib/api";
import {
  formatDate, formatDateTime, isIsoDay, todayIso,
} from "../lib/datetime";
import { fmtMoney2, fmtNumber, fmtQuantity } from "../lib/formatters";
import { couldBe, dateDoubt } from "../lib/invoiceDates";
import {
  addsUpTo, explainGap, isCharge, isCredit, isUsed, lineBody, lineFromDetail,
  lineProblem, MOST_LINES, needsCaseSize, newItemGap, newItemLines, pieces,
  signedPaper, signedTax, taxInItsBox, type LineDraft,
} from "../lib/invoiceLines";
import {
  paymentBody, useHasDailyBook, type PaidHow, type Payment,
} from "../lib/invoicePayment";
import { gapSentence, gapWords } from "../lib/invoiceWords";
import { cents } from "../lib/itemPrice";
import { hasPermission } from "../lib/permissions";
import { showFirstError } from "../lib/showFirstError";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { useDirtyBaseline, useUnsavedGuard } from "../lib/useUnsavedGuard";
import styles from "./PurchaseInvoiceForm.module.css";
import { t, tn, useT } from "../i18n";

// /app/purchase-invoices/new + /purchase-invoices/:id: one vendor
// invoice as it is printed. Who and how it was paid, then the items
// (components/InvoiceLines), then what the paper adds. The bar at the
// bottom holds the page's total against the paper's.
//
// Two steps (owner, 2026-12-26): Save keeps the paper, whatever is still
// missing on it; Verify is somebody saying "this is right", and only
// then its goods count in stock and in what items cost.

/** The vendor picker's "+ New vendor" choice (never a vendor id). */
const NEW_VENDOR = "new";

export default function PurchaseInvoiceForm() {
  const params = useParams();
  const id = params.id != null ? Number(params.id) : null;
  const existing = useInvoice(id);
  const t = useT();

  // A later refresh that failed takes no half-keyed invoice away.
  if (id != null && !existing.data) {
    return (
      <PageShell maxWidth="72rem">
        {existing.isLoading ? <Loading /> : (
          <ErrorState
            message={t("invForm.loadFailed")}
            onRetry={() => { void existing.refetch(); }}
          />
        )}
      </PageShell>
    );
  }
  return (
    <InvoiceForm key={id ?? "new"} existing={existing.data?.invoice ?? null} />
  );
}

type Refused = Partial<Record<
  "vendor" | "number" | "date" | "paidOn" | "dueDate", string
>>;

/** What the person answered the server's questions with, and what they
 *  pressed. */
interface Said {
  verify: boolean; cameAfter?: boolean; anotherPaper?: boolean;
  /** The paper says what the items add up to. */
  paperSays?: number;
}
type Asked<T> = (NonNullable<T> & { said: Said }) | null;

function paymentOf(invoice: InvoiceDetail | null): Payment {
  return {
    how: invoice == null || invoice.status !== "paid"
      ? "open" : invoice.paid_how as PaidHow,
    checkNumber: invoice?.check_number ?? "",
    // Cash is mostly the register's.
    fromRegister: invoice?.paid_how === "cash" ? invoice.paid_from_register : true,
    paidOn: invoice?.paid_on ?? "",
  };
}

function InvoiceForm({ existing: opened }: { existing: InvoiceDetail | null }) {
  // As it was when its boxes were filled. Read again behind them (the
  // Wi-Fi was gone for a while), it may be somebody else's by now.
  const [existing] = useState(opened);
  useT(); // re-render on a language switch
  const vendors = useVendors();
  const departments = useDepartments().data?.departments ?? [];
  const navigate = useNavigate();
  const { state: cameFrom } = useLocation();
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const hasDailyBook = useHasDailyBook();
  const canVerify = hasPermission("purchases_verify", "update");
  const canEdit = hasPermission("purchases", "update");
  // Vendors are the price book's: adding one from here needs its Edit
  // right, the same as on the Price book page.
  const canAddVendor = hasPermission("catalog", "update");
  const verified = existing?.verified_at != null;

  const [vendorId, setVendorId] = useState(
    existing != null ? String(existing.vendor_id) : "",
  );
  const [number, setNumber] = useState(existing?.invoice_number ?? "");
  const [invoiceDate, setInvoiceDate] = useState(
    existing?.invoice_date ?? todayIso(),
  );
  const [payment, setPayment] = useState(() => paymentOf(existing));
  // The day it was paid follows the invoice's until somebody types one.
  const [dayTyped, setDayTyped] = useState(existing?.status === "paid");
  const [lines, setLines] = useState<LineDraft[]>(
    () => existing?.lines.map((l) => lineFromDetail(l, verified)) ?? [],
  );
  const [taxTyped, setTax] = useState(
    () => taxInItsBox(existing?.tax ?? 0, existing?.paper_total ?? null, lines),
  );
  const [paper, setPaper] = useState<number | null>(existing?.paper_total ?? null);
  const paperBox = useRef<HTMLDivElement>(null);
  const [dueDate, setDueDate] = useState(existing?.due_date ?? "");
  const [notes, setNotes] = useState(existing?.notes ?? "");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refused, setRefused] = useState<Refused>({});
  /** Which missing things the lines show. */
  const [checked, setChecked] = useState<Checked>("no");
  // A scan is on its way, or put nothing on the invoice yet.
  const [scanWaiting, setScanWaiting] = useState<Waiting>("");
  // Asked before Verify: a date that is unusual, a paper all of which
  // went back, one that says something else than the lines, or whose
  // total nobody typed.
  const [asking, setAsking] = useState<
    "date" | "back" | "unequal" | "untyped" | null
  >(null);
  // The date somebody said is right, or verified before.
  const [sureOf, setSureOf] = useState(
    verified || existing?.was_verified ? existing.invoice_date : "",
  );
  // It all went back: somebody said so, or it was verified like that.
  const [sureBack, setSureBack] = useState(
    () => (verified || existing?.was_verified === true) && isCredit(lines),
  );
  // "No, it came in": the switch beside the scan box starts over too.
  const [turned, setTurned] = useState(0);
  // The server asks: one much like it is saved already.
  const [same, setSame] = useState<Asked<ReturnType<typeof sameInvoiceQuestion>>>(null);
  // An item counted on the invoice's own date: asked at Verify.
  const [counted, setCounted] = useState<Asked<ReturnType<typeof countQuestion>>>(null);
  const [addingVendor, setAddingVendor] = useState(false);

  const paid: Payment = dayTyped ? payment : {
    ...payment,
    paidOn: existing == null && isIsoDay(invoiceDate) && invoiceDate < todayIso()
      ? invoiceDate : todayIso(),
  };
  const used = lines.filter(isUsed);
  const tax = signedTax(taxTyped, used);
  const adds = addsUpTo(used, tax);
  const owed = paper == null ? null : signedPaper(paper, used, adds);
  const gap = owed == null ? 0 : cents(owed - adds);

  // What Verify vouches for; the payment, the due date and the notes
  // are outside it and change without a second look.
  const lineBodies = used.map(lineBody);
  // (Their order is no part of it: a scan puts its line on top.)
  const goods = lineBodies.map((l) => JSON.stringify(l)).sort();
  const linesChanged = useDirtyBaseline(goods).dirty;
  const figuresChanged = useDirtyBaseline({
    vendorId, number: number.trim(), invoiceDate, tax, owed, goods,
  }).dirty;
  const paymentChanged = useDirtyBaseline({ payment, dayTyped }).dirty;
  const restChanged = useDirtyBaseline({ dueDate, notes: notes.trim() }).dirty;
  const dirty = figuresChanged || paymentChanged || restChanged;
  const guard = useUnsavedGuard((dirty || scanWaiting !== "") && !busy, {
    message: t("invForm.unsaved"),
  });
  const clear = (field: keyof Refused) =>
    setRefused((cur) => ({ ...cur, [field]: undefined }));

  function changePayment(change: Partial<Payment>) {
    setPayment((cur) => ({ ...cur, ...change }));
    if (change.paidOn != null) setDayTyped(true);
    else if (change.how != null && !payment.paidOn) setDayTyped(false);
    clear("paidOn");
  }

  /** What was wrong may be right now: the boxes in red still say it. */
  const changeLines = useCallback((next: LineDraft[]) => {
    setLines(next);
    setError(null);
  }, []);
  /** A line that just came on is not in red already. */
  const added = useCallback(() => setChecked("no"), []);

  /** The scanner was used. A question about the items is over with it:
   *  there is one more. */
  function takeScan(code: string): boolean {
    if (busy) {
      toast({
        message: t("invForm.scannedWhileSaving", { code }),
        tone: "warning", duration: 15000,
      });
      return false;
    }
    setAsking(null);
    setSame(null);
    setCounted(null);
    return true;
  }

  function stop(message: string | null, missing: Refused = {}) {
    setError(message);
    setRefused(missing);
    showFirstError();
  }

  /** "Sent back" was on for goods that came in: all of it is turned,
   *  also the minus a save gave the paper's own figures. */
  function cameIn() {
    changeLines(lines.map((l) => ({ ...l, sentBack: false })));
    setTax(Math.abs(taxTyped));
    setPaper((cur) => cur && Math.abs(cur));
    setTurned((n) => n + 1);
    toast({ message: t("invForm.cameInNow"), tone: "success", duration: 8000 });
  }

  /** `sure`: what the person just said is right. */
  function press(verify: boolean, sure: { date?: boolean; back?: boolean } = {}) {
    const dated = sure.date || sureOf === invoiceDate;
    const wentBack = sure.back || sureBack;
    setChecked(verify ? "verify" : "save");
    if (!vendorId) return stop(null, { vendor: t("invForm.vendorNeeded") });
    if (!number.trim()) return stop(null, { number: t("invForm.numberNeeded") });
    if (!isIsoDay(invoiceDate)) return stop(null, { date: t("invForm.dateNeeded") });
    if (!couldBe(invoiceDate)) return stop(null, { date: t("invForm.dateWrong") });
    if (paid.how !== "open" && !isIsoDay(paid.paidOn)
      && (paid.how !== "" || paid.paidOn)) {
      return stop(null, { paidOn: t("invForm.dateNeeded") });
    }
    if (paid.how !== "open" && paid.paidOn && !couldBe(paid.paidOn)) {
      return stop(null, { paidOn: t("invForm.dateWrong") });
    }
    if (dueDate && !couldBe(dueDate)) return stop(null, { dueDate: t("invForm.dateWrong") });
    if (used.length > MOST_LINES) {
      return stop(t("invForm.tooManyLines", { most: fmtNumber(MOST_LINES) }));
    }
    if (used.some(lineProblem)) return stop(t("invForm.lineMissing"));
    if (scanWaiting) {
      return stop(t(scanWaiting === "looking" ? "invForm.scanLooking" : "invForm.scanWaiting"));
    }
    if (used.length === 0 && !tax && !owed) return stop(t("invForm.nothingYet"));
    if (verify) {
      const open = newItemLines(used).filter((l) => newItemGap(l, departments) != null);
      if (open.length > 0) return stop(tn("invForm.finishFirst", open.length, fmtNumber));
      if (used.some(needsCaseSize)) return stop(t("invForm.caseSizeFirst"));
      const ask = !dated && dateDoubt(invoiceDate) != null ? "date"
        : !wentBack && isCredit(used) ? "back"
        : owed == null ? "untyped" : gap !== 0 ? "unequal" : null;
      if (ask != null) {
        setError(null);
        setRefused({});
        return setAsking(ask);
      }
    }
    void save({ verify });
  }

  async function save(said: Said) {
    const { verify, cameAfter } = said;
    setBusy(true);
    setError(null);
    setRefused({});
    // Goods sent back scanned first look like a credit memo. It is one
    // once it adds up, a person verifies it, or it was one before; until
    // then the figures are what stands in their boxes.
    const settled = verify || gap === 0 || (paper ?? 0) < 0
      || (existing?.paper_total ?? 0) < 0;
    const figures = {
      vendor_id: Number(vendorId), invoice_number: number.trim(),
      invoice_date: invoiceDate, tax: settled ? tax : taxTyped,
      paper_total: said.paperSays ?? (settled ? owed : paper),
    };
    const rest = { due_date: dueDate || null, notes: notes.trim() };
    const answer = cameAfter == null ? {} : { came_after_count: cameAfter };
    const another_paper = said.anotherPaper ?? false;
    const counting = verify ? { verify: true, ...answer } : {};
    try {
      const result = existing == null
        ? await createInvoice({
          ...figures, ...rest, ...paymentBody(paid, hasDailyBook), ...counting,
          verify, another_paper, lines: lineBodies,
        } satisfies InvoiceWrite)
        : await updateInvoice(existing.id, {
          ...rest, clear_due_date: !dueDate, ...counting,
          ...(another_paper ? { another_paper } : {}),
          // Changed since this page was opened: refused, not written over.
          seen_at: existing.updated_at,
          ...(figuresChanged || !verified ? figures : {}),
          ...(linesChanged || !verified ? { lines: lineBodies } : {}),
          ...(paymentChanged ? paymentBody(paid, hasDailyBook) : {}),
        });
      purchasesChanged(qc);
      setSame(null);
      setCounted(null);
      say(result.invoice.id, result.invoice.verified_at != null, verify, result.prices_to_check);
      const list = (cameFrom as { list?: string } | null)?.list ?? "";
      guard.proceed(() => navigate(`/purchase-invoices${list}`));
    } catch (err) {
      const twin = sameInvoiceQuestion(err);
      const goods = countQuestion(err);
      setSame(twin && { ...twin, said });
      setCounted(goods && { ...goods, said });
      if (twin == null && goods == null) refuse(err);
    } finally {
      setBusy(false);
    }
  }

  function refuse(err: unknown) {
    const message = apiErrorMessage(err, t("invForm.saveFailed"));
    const box = refusedBox(err);
    if (box == null) stop(message);
    else stop(null, { [box]: message });
  }

  /** What the save did, on the list it goes back to. */
  function say(id: number, counts: boolean, verify: boolean, toCheck: number) {
    if (!verify) {
      toast({
        message: counts ? t("invForm.saved")
          : verified ? t("invForm.savedVerifyAgain") : t("invForm.savedToVerify"),
        tone: "success", duration: 6000,
      });
      return;
    }
    const units = used.filter((l) => !isCharge(l) && !l.sentBack)
      .reduce((sum, l) => sum + pieces(l), 0);
    toast({
      message: [
        t("invForm.verifiedNow"),
        units > 0 ? tn("invForm.piecesReceived", units, fmtQuantity) : "",
        toCheck > 0 && hasPermission("catalog", "update")
          ? tn("invForm.pricesToCheck", toCheck, fmtNumber) : "",
      ].filter(Boolean).join(" "),
      tone: "success", duration: 9000,
      // A corrected one was verified before: there is no going back to
      // what stood on it then.
      ...(verified || existing?.was_verified
        || !canEdit ? {} : {
        action: {
          label: t("bell.undo"),
          onClick: () => {
            void updateInvoice(id, { verify: false }).then(() => {
              purchasesChanged(qc);
              toast({ message: t("invForm.unverified"), tone: "info" });
            }).catch((err: unknown) => toastApiError(err, t("inv.updateFailed")));
          },
        },
      }),
    });
  }

  const known = vendors.data?.vendors ?? [];
  const vendorName = known.find((v) => String(v.id) === vendorId)?.name
    ?? existing?.vendor_name ?? "";
  const title = existing == null ? t("invForm.newCrumb")
    : `${existing.vendor_name} ${existing.invoice_number}`;
  const leave = (label: string) => (
    <Button
      tone="secondary" type="button"
      onClick={() => guard.confirmLeave(() => navigate(
        `/purchase-invoices${(cameFrom as { list?: string } | null)?.list ?? ""}`,
      ))}
    >
      {label}
    </Button>
  );
  const verifies = canVerify && (!verified || figuresChanged);
  return (
    <PageShell maxWidth="72rem">
      <PageCrumbs current={existing == null ? title : existing.invoice_number} />
      <PageHeader
        title={title} tip={t("invForm.tip")}
        subtitle={existing != null && (
          <State invoice={existing} changed={verified && figuresChanged} />
        )}
      />
      {/* The order of the paper: who, what, how much. */}
      <form
        onSubmit={(e) => e.preventDefault()} autoComplete="off"
        className="ds-form ds-form--roomy"
        inert={busy} // what changes now would not be on what is saved
      >
        <Card>
          {vendors.isError && (
            <ErrorState
              message={t("invForm.vendorsFailed")}
              onRetry={() => { void vendors.refetch(); }}
            />
          )}
          <div className={styles.who}>
            <Field label={t("inv.colVendor")} required error={refused.vendor}>
              <Select
                value={vendorId}
                onChange={(e) => {
                  if (e.target.value === NEW_VENDOR) return setAddingVendor(true);
                  setVendorId(e.target.value);
                  clear("vendor");
                }}
              >
                <option value="" disabled>{t("invForm.pickVendor")}</option>
                {/* The invoice's own vendor, also when it is no
                    longer in the list (deleted since). */}
                {existing != null && !known.some((v) => v.id === existing.vendor_id) && (
                  <option value={existing.vendor_id}>{existing.vendor_name}</option>
                )}
                {known.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
                {canAddVendor && (
                  <option value={NEW_VENDOR}>{t("invForm.newVendor")}</option>
                )}
              </Select>
            </Field>
            <Field label={t("invForm.number")} required error={refused.number}>
              <Input
                type="text" value={number} maxLength={60} data-own-scan
                onChange={(e) => { setNumber(e.target.value); clear("number"); }}
              />
            </Field>
            <Field label={t("invForm.invoiceDate")} required error={refused.date}>
              <DateInput
                value={invoiceDate}
                onChange={(e) => { setInvoiceDate(e.target.value); clear("date"); }}
              />
            </Field>
          </div>
          <div className={styles.paid}>
            <PaymentFields
              value={paid} onChange={changePayment}
              ways={["open", "cash", "check", "bank"]}
              question={t("invForm.howPaid")} dateError={refused.paidOn}
            />
          </div>
        </Card>
        <Card>
          <InvoiceLines
            key={turned} lines={lines} setLines={changeLines} checked={checked}
            onWaiting={setScanWaiting} onScan={takeScan} onAdded={added}
          />
        </Card>
        <Card>
          <div className={styles.rest}>
            <MoneyInput
              label={t("invForm.tax")} value={taxTyped} onChange={setTax}
              placeholder="0.00" allowNegative fullWidth
            />
            <Field label={t("invForm.dueDate")} error={refused.dueDate}>
              <DateInput
                value={dueDate}
                onChange={(e) => { setDueDate(e.target.value); clear("dueDate"); }}
              />
            </Field>
            <Field label={t("invForm.notes")}>
              <Textarea
                value={notes} maxLength={500} rows={1}
                onChange={(e) => setNotes(e.target.value)}
              />
            </Field>
          </div>
        </Card>
        <FormActions
          guard={guard}
          summary={(
            <>
              {error && (
                <div data-save-error tabIndex={-1} className={styles.error}>
                  <Alert tone="error">{error}</Alert>
                </div>
              )}
              <InvoiceBar
                lines={lines} adds={adds} paper={owed} typed={paper}
                paperBox={paperBox} onPaper={setPaper}
                onTurn={(line) => changeLines(lines.map((l) => (
                  l.key === line.key ? { ...l, sentBack: !l.sentBack } : l
                )))}
              />
            </>
          )}
        >
          {verified && !dirty ? leave(t("common.close")) : (
            <>
              {(verified || !canVerify) && leave(t("common.cancel"))}
              {(!verified || !verifies) && (
                <Button
                  tone={verifies ? "secondary" : "primary"} type="button"
                  disabled={busy} onClick={() => press(false)}
                >
                  {t("common.save")}
                </Button>
              )}
              {verifies && (
                <Button type="button" busy={busy} disabled={busy} onClick={() => press(true)}>
                  {t("invForm.saveVerify")}
                </Button>
              )}
            </>
          )}
        </FormActions>
      </form>
      <VendorModal
        open={addingVendor} existing={null}
        onClose={() => setAddingVendor(false)}
        onDone={(vendor: Vendor) => {
          setAddingVendor(false);
          setVendorId(String(vendor.id));
          clear("vendor");
          void qc.invalidateQueries({ queryKey: ["catalog", "vendors"] });
        }}
      />
      <Modal
        open={asking === "date"} size="sm" title={t("invForm.dateAskTitle")}
        onClose={() => setAsking(null)}
        actions={(
          <ModalActions>
            <Button
              tone="secondary"
              onClick={() => {
                setAsking(null);
                setSureOf(invoiceDate);
                press(true, { date: true });
              }}
            >
              {t("invForm.dateRight")}
            </Button>
            <Button
              data-first-focus
              onClick={() => {
                setAsking(null);
                stop(null, { date: t("invForm.dateAsPrinted") });
              }}
            >
              {t("invForm.dateChange")}
            </Button>
          </ModalActions>
        )}
      >
        <p className={styles.ask}>
          {t(invoiceDate > todayIso() ? "invForm.dateAhead" : "invForm.dateOld", {
            date: formatDate(invoiceDate),
          })}
        </p>
      </Modal>
      <Modal
        open={same != null} disabled={busy} size="sm"
        title={t("invForm.sameTitle")} onClose={() => setSame(null)}
        actions={(
          <ModalActions>
            <Button
              tone="secondary" disabled={busy}
              onClick={() => { if (same) void save({ ...same.said, anotherPaper: true }); }}
            >
              {t("invForm.sameNo")}
            </Button>
            <Button
              disabled={busy} data-first-focus
              onClick={() => {
                const twin = same;
                setSame(null);
                guard.confirmLeave(() => (canEdit
                  ? navigate(`/purchase-invoices/${twin?.invoice_id}`, { state: cameFrom })
                  : navigate(`/purchase-invoices?q=${encodeURIComponent(twin?.number ?? "")}`)));
              }}
            >
              {t(canEdit ? "invForm.sameYes" : "invForm.sameYesList")}
            </Button>
          </ModalActions>
        )}
      >
        <p className={styles.ask}>
          {t("invForm.sameBody", {
            vendor: vendorName, number: same?.number ?? "",
            date: formatDate(same?.date ?? ""), total: fmtMoney2(same?.total ?? 0),
          })}
        </p>
      </Modal>
      <Modal
        open={asking === "back"} size="sm" title={t("invForm.backTitle")}
        onClose={() => setAsking(null)}
        actions={(
          <ModalActions>
            <Button
              tone="secondary"
              onClick={() => {
                setAsking(null);
                setSureBack(true);
                press(true, { date: true, back: true });
              }}
            >
              {t("invForm.backYes")}
            </Button>
            <Button data-first-focus onClick={() => { setAsking(null); cameIn(); }}>
              {t("invForm.backNo")}
            </Button>
          </ModalActions>
        )}
      >
        <p className={styles.ask}>{t("invForm.backBody")}</p>
      </Modal>
      <Modal
        open={asking === "untyped"} size="sm"
        title={t("invForm.untypedTitle", { adds: fmtMoney2(adds) })}
        onClose={() => setAsking(null)}
        actions={(
          <ModalActions>
            <Button
              tone="secondary"
              onClick={() => { setAsking(null); void save({ verify: true, paperSays: adds }); }}
            >
              {t("invForm.untypedYes", { adds: fmtMoney2(adds) })}
            </Button>
            <Button
              data-first-focus
              onClick={() => {
                setAsking(null);
                window.setTimeout(() => paperBox.current?.querySelector("input")?.focus(), 0);
              }}
            >
              {t("invForm.untypedNo")}
            </Button>
          </ModalActions>
        )}
      >
        <p className={styles.ask}>{t("invForm.untypedBody")}</p>
      </Modal>
      <Modal
        open={asking === "unequal"} size="sm" title={gapWords(owed ?? 0, adds)}
        onClose={() => setAsking(null)}
        actions={(
          <ModalActions>
            <Button
              tone="secondary"
              onClick={() => { setAsking(null); void save({ verify: true }); }}
            >
              {t("invForm.verifyAnyway")}
            </Button>
            <Button data-first-focus onClick={() => setAsking(null)}>
              {t("invForm.lookAtItems")}
            </Button>
          </ModalActions>
        )}
      >
        <p className={styles.ask}>
          {t("invForm.unequalBody", {
            adds: fmtMoney2(adds), paper: fmtMoney2(owed ?? 0),
          })}{" "}
          {gapSentence(explainGap(used, gap))}
        </p>
      </Modal>
      <Modal
        open={counted != null} disabled={busy} size="sm"
        title={t("invForm.countedTitle")} onClose={() => setCounted(null)}
        actions={(
          <ModalActions>
            <Button
              tone="secondary" disabled={busy}
              onClick={() => { if (counted) void save({ ...counted.said, cameAfter: false }); }}
            >
              {t("invForm.countedBefore")}
            </Button>
            <Button
              disabled={busy}
              onClick={() => { if (counted) void save({ ...counted.said, cameAfter: true }); }}
            >
              {t("invForm.countedAfter")}
            </Button>
          </ModalActions>
        )}
      >
        <p className={styles.ask} data-first-focus tabIndex={-1}>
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

/** Verified by whom, or still to verify and who entered it. */
function State({ invoice, changed }: { invoice: InvoiceDetail; changed: boolean }) {
  if (changed || (invoice.verified_at == null && invoice.was_verified)) {
    return <Pill tone="warning">{t("invForm.changedVerifyAgain")}</Pill>;
  }
  if (invoice.verified_at != null) {
    const date = formatDateTime(invoice.verified_at);
    return (
      <Pill tone="success">
        <span>
          <span aria-hidden="true">✓ </span>
          {invoice.verified_by
            ? t("invForm.verifiedBy", { name: invoice.verified_by, date })
            : t("invForm.verifiedOn", { date })}
        </span>
      </Pill>
    );
  }
  return (
    <>
      <Pill tone="warning">{t("inv.toVerify")}</Pill>
      {invoice.entered_by && (
        <>{" "}{t("invForm.enteredBy", { name: invoice.entered_by })}</>
      )}
    </>
  );
}
