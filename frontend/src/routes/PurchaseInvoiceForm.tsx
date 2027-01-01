import { useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { useNavigate, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  countQuestion, createInvoice, purchasesChanged, refusedBox,
  sameInvoiceQuestion, updateInvoice, useInvoice, useVendors,
  type InvoiceDetail, type InvoiceSaved, type InvoiceWrite, type Vendor,
} from "../api/catalog";
import { useDepartments } from "../api/dayclose";
import { InvoiceBar } from "../components/InvoiceBar";
import { BarcodeIcon, PencilIcon } from "../components/InvoiceIcons";
import type { Checked } from "../components/InvoiceLine";
import { InvoiceLines, type LinesHandle } from "../components/InvoiceLines";
import type { Waiting } from "../components/InvoiceScan";
import { InvoiceCount } from "../components/InvoiceScanned";
import { BankRowLink, InvoiceState, InvoiceView } from "../components/InvoiceView";
import { PageCrumbs } from "../components/PageCrumbs";
import { PageState } from "../components/PageState";
import { PaymentFields } from "../components/PaymentFields";
import { PickOrAdd } from "../components/PickOrAdd";
import { VendorModal } from "../components/PriceBookForms";
import {
  Alert, Button, ButtonLink, Card, DateInput, ErrorState, Field, FormActions,
  InfoTip, Input, Loading, Modal, ModalActions, MoneyInput, PageHeader, PageShell,
  Section, Textarea, useToast,
} from "../components/ui";
import { apiErrorMessage } from "../lib/api";
import { formatDate, isIsoDay, todayIso } from "../lib/datetime";
import { fmtMoney2, fmtNumber, fmtQuantity } from "../lib/formatters";
import { couldBe, dateDoubt } from "../lib/invoiceDates";
import {
  addsUpTo, asCameIn, explainGap, isCharge, isCredit, isUsed, isWaiting, lineBody, linesFromDetail,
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
import { useMarkOnClick } from "../lib/useMarkOnClick";
import { useDirtyBaseline, useUnsavedGuard } from "../lib/useUnsavedGuard";
import { leftAt } from "../lib/places";
import styles from "./PurchaseInvoiceForm.module.css";
import { t, tn, useT } from "../i18n";

// /app/purchase-invoices/new + /purchase-invoices/:id: one vendor
// invoice as it is printed. Who and how it was paid, then the items
// (components/InvoiceLines), then what the paper adds. The bar at the
// bottom holds the page's total against the paper's.
//
// A new one goes in step by step (owner, 2026-12-28): what the paper
// says; then everything on it scanned in one go, only its UPC and how
// many (2026-12-30); "Next" looks all of it up and opens the table with it
// filled, and "Back" there goes to the scanning again. "By hand" goes from
// the paper to the table. A saved one opens whole.
//
// Two steps (owner, 2026-12-26): Save keeps the paper, whatever is still
// missing on it; Verify is somebody saying "this is right", and only
// then its goods count in stock and in what items cost.

export default function PurchaseInvoiceForm() {
  const params = useParams();
  const id = params.id != null ? Number(params.id) : null;
  const existing = useInvoice(id);
  const t = useT();

  // A later refresh that failed takes no half-keyed invoice away.
  if (id != null && !existing.data) {
    return (
      <PageState current={t("invForm.title")} title={t("invForm.title")}>
        {existing.isLoading ? <Loading /> : (
          <ErrorState
            message={t("invForm.loadFailed")}
            onRetry={() => { void existing.refetch(); }}
          />
        )}
      </PageState>
    );
  }
  const invoice = existing.data?.invoice ?? null;
  return invoice != null && !hasPermission("purchases", "update")
    ? <LookOnly key={id} invoice={invoice} />
    : <InvoiceForm key={id ?? "new"} existing={invoice} />;
}

const titleOf = (invoice: InvoiceDetail) =>
  `${invoice.vendor_name} ${invoice.invoice_number}`;

const LIST = "/purchase-invoices";

function LookOnly({ invoice }: { invoice: InvoiceDetail }) {
  return (
    <PageShell>
      <PageCrumbs current={invoice.invoice_number} />
      <PageHeader
        title={titleOf(invoice)} subtitle={<InvoiceState invoice={invoice} />}
        actions={(
          <ButtonLink to={leftAt(LIST)} tone="secondary">{t("common.close")}</ButtonLink>
        )}
      />
      <InvoiceView invoice={invoice} />
    </PageShell>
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

/** Where a new invoice stands: the paper, the scanning, all of it. */
type Step = "paper" | "scan" | "all";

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
  const qc = useQueryClient();
  const toast = useToast();
  const marksFigures = useMarkOnClick();
  const hasDailyBook = useHasDailyBook();
  const canVerify = hasPermission("purchases_verify", "update");
  // Vendors are the price book's: adding one from here needs its Edit
  // right, the same as on the Price book page.
  const canAddVendor = hasPermission("catalog", "update");
  const verified = existing?.verified_at != null;
  // Now, or before somebody changed it.
  const wasVerified = verified || existing?.was_verified === true;

  const [step, setStep] = useState<Step>(existing == null ? "paper" : "all");
  // How its items go in, and that the whole page was there once.
  const [way, setWay] = useState<"" | "scan" | "hand">("");
  const [seenAll, setSeenAll] = useState(existing != null);
  // On the way to the table, everything scanned is looked up.
  const items = useRef<LinesHandle>(null);
  const [lookingUp, setLookingUp] = useState(false);
  const moves = useRef(0);
  // The new item whose popup is open.
  const [finishing, setFinishing] = useState<string | null>(null);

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
    () => linesFromDetail(existing?.lines ?? []),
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
    wasVerified ? existing.invoice_date : "",
  );
  // It all went back: somebody said so, or it was verified like that.
  const [sureBack, setSureBack] = useState(
    () => wasVerified && isCredit(lines),
  );
  // "No, it came in": the switch beside the scan box starts over too.
  const [turned, setTurned] = useState(0);
  // The server asks: one much like it is saved already.
  const [same, setSame] = useState<Asked<ReturnType<typeof sameInvoiceQuestion>>>(null);
  // An item counted the day its goods came: asked at Verify.
  const [counted, setCounted] = useState<Asked<ReturnType<typeof countQuestion>>>(null);
  const [addingVendor, setAddingVendor] = useState(false);

  const paid: Payment = dayTyped ? payment : {
    ...payment,
    paidOn: existing == null && isIsoDay(invoiceDate) && invoiceDate < todayIso()
      ? invoiceDate : todayIso(),
  };
  const used = lines.filter(isUsed);
  // What the next Verify puts in the stock: an item goes in once.
  const inStock = useMemo(() => new Set(
    existing?.lines.filter((l) => l.in_stock).map((l) => l.item_id),
  ), [existing]);
  const goingIn = used.filter((l) => !isCharge(l) && !inStock.has(l.itemId));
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
    // Scanned before anybody said how: that is how.
    if (step === "paper") goTo("scan", "scan");
    return true;
  }

  function goTo(next: Step, how = way) {
    moves.current += 1;
    setStep(next);
    setWay(how);
    setError(null);
    setRefused({});
    if (next === "all") setSeenAll(true);
  }

  /** The table, once it is known what everything scanned is. */
  async function openTable(how = way) {
    // A number typed by hand may be the vendor's own: which vendor?
    if (!vendorId && lines.some((l) => l.lookUp === "hand")) {
      goTo("paper");
      return stop(null, { vendor: t("invForm.vendorNeeded") });
    }
    const from = moves.current;
    setLookingUp(true);
    const why = await items.current?.lookUp() ?? null;
    // At once: what is scanned after this is looked up in the table.
    flushSync(() => {
      setLookingUp(false);
      if (moves.current !== from) return; // gone back meanwhile
      if (why == null) goTo("all", how);
      else setError(why);
    });
    if (why != null) showFirstError();
  }

  function stop(message: string | null, missing: Refused = {}) {
    setError(message);
    setRefused(missing);
    showFirstError();
  }

  /** "Sent back" was on for goods that came in: all of it is turned,
   *  also the minus a save gave the paper's own figures. */
  function cameIn() {
    changeLines(lines.reduce(asCameIn, lines));
    setTax(Math.abs(taxTyped));
    setPaper((cur) => cur && Math.abs(cur));
    setTurned((n) => n + 1);
    toast({ message: t("invForm.cameInNow"), tone: "success", duration: 8000 });
  }

  /** What every invoice has to say, one thing at a time. */
  function missingOnPaper(): Refused | null {
    if (!vendorId) return { vendor: t("invForm.vendorNeeded") };
    if (!number.trim()) return { number: t("invForm.numberNeeded") };
    if (!isIsoDay(invoiceDate)) return { date: t("invForm.dateNeeded") };
    if (!couldBe(invoiceDate)) return { date: t("invForm.dateWrong") };
    if (paid.how === "open") return null;
    if (!isIsoDay(paid.paidOn) && (paid.how !== "" || paid.paidOn)) {
      return { paidOn: t("invForm.dateNeeded") };
    }
    return paid.paidOn && !couldBe(paid.paidOn)
      ? { paidOn: t("invForm.dateWrong") } : null;
  }

  function choose(how: "scan" | "hand") {
    const missing = missingOnPaper();
    if (missing) return stop(null, missing);
    // Back from the scanning, there may be something to look up.
    if (how === "hand" && lines.some(isWaiting)) return void openTable(how);
    goTo(how === "scan" ? "scan" : "all", how);
  }

  /** `sure`: what the person just said is right. */
  function press(verify: boolean, sure: { date?: boolean; back?: boolean } = {}) {
    const dated = sure.date || sureOf === invoiceDate;
    const wentBack = sure.back || sureBack;
    setChecked(verify ? "verify" : "save");
    const missing = missingOnPaper();
    if (missing) return stop(null, missing);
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
      const first = open.length > 0 ? tn("invForm.finishFirst", open.length, fmtNumber)
        : used.some(needsCaseSize) ? t("invForm.caseSizeFirst") : null;
      if (first) {
        // A verified one has no Save beside this button.
        const why = verified ? first : `${first} ${t("invForm.orSave")}`;
        if (open.length === 0) return stop(why);
        setError(why);
        setRefused({});
        return setFinishing(open[0].code);
      }
      const ask = !dated && dateDoubt(invoiceDate) != null ? "date"
        : !wentBack && goingIn.length > 0 && isCredit(used) ? "back"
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
      say(result.invoice.verified_at != null, verify, result);
      guard.proceed(() => navigate(leftAt(LIST)));
    } catch (err) {
      const twin = sameInvoiceQuestion(err);
      const goods = countQuestion(err);
      setSame(twin && { ...twin, said });
      setCounted(goods && { ...goods, said });
      if (twin == null && goods == null) refuse(err);
      // Only here: once saved the page stays busy until the next one is
      // there, so nothing asks about "unsaved" edits or saves it twice.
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
  function say(
    counts: boolean, verify: boolean,
    {
      prices_to_check: toCheck, prices_changed: changed,
      prices_at_register: atRegister,
    }: InvoiceSaved,
  ) {
    if (!verify) {
      toast({
        message: counts ? t("invForm.saved")
          : wasVerified ? t("invForm.savedVerifyAgain") : t("invForm.savedToVerify"),
        tone: "success", duration: 6000,
      });
      return;
    }
    const units = goingIn.filter((l) => !l.sentBack)
      .reduce((sum, l) => sum + pieces(l), 0);
    // The page it opens lists these two; a price the register never had
    // is on neither list.
    const mayCheck = toCheck + atRegister > 0 && hasPermission("catalog", "update");
    toast({
      message: [
        t("invForm.verifiedNow"),
        units > 0 ? tn("invForm.piecesReceived", units, fmtQuantity) : "",
        changed > 0 ? tn("invForm.pricesChanged", changed, fmtNumber) : "",
        mayCheck && toCheck > 0 ? tn("invForm.pricesToCheck", toCheck, fmtNumber) : "",
      ].filter(Boolean).join(" "),
      tone: "success", duration: 9000,
      action: mayCheck ? {
        label: t("invForm.checkPrices"),
        onClick: () => navigate("/price-book?tab=checks"),
      } : undefined,
    });
  }

  const known = vendors.data?.vendors ?? [];
  const vendorName = known.find((v) => String(v.id) === vendorId)?.name
    ?? existing?.vendor_name ?? "";
  // The invoice's own vendor too when it is no longer in the list
  // (deleted since).
  const pickable = existing == null || known.some((v) => v.id === existing.vendor_id)
    ? known : [{ id: existing.vendor_id, name: existing.vendor_name }, ...known];
  const title = existing == null ? t("invForm.newCrumb")
    : titleOf(existing);
  const leave = (label: string) => (
    <Button
      tone="secondary" type="button"
      onClick={() => guard.confirmLeave(() => navigate(leftAt(LIST)))}
    >
      {label}
    </Button>
  );
  const toTheScans = way === "scan" && (
    <Button
      tone="secondary" type="button" disabled={busy} onClick={() => goTo("scan")}
    >
      {t("common.back")}
    </Button>
  );
  const verifies = canVerify && (!verified || figuresChanged);
  const stepSays = step === "paper" ? t("invForm.stepPaper")
    : step === "scan" ? t("invForm.stepScan")
      : t(way === "scan" ? "invForm.stepCheck" : "invForm.stepHand");
  return (
    <PageShell>
      <PageCrumbs current={existing == null ? title : existing.invoice_number} />
      <PageHeader
        title={title} tip={t("invForm.tip")}
        subtitle={existing != null ? (
          <InvoiceState invoice={existing} changed={verified && figuresChanged} />
        ) : stepSays}
      />
      {/* The order of the paper: who, what, how much. */}
      <form
        onSubmit={(e) => e.preventDefault()} autoComplete="off"
        className="ds-form ds-form--roomy" {...marksFigures}
        inert={busy} // what changes now would not be on what is saved
      >
        {step !== "scan" && <Card>
          {vendors.isError && (
            <ErrorState
              message={t("invForm.vendorsFailed")}
              onRetry={() => { void vendors.refetch(); }}
            />
          )}
          <div className={styles.who}>
            <PickOrAdd
              label={t("inv.colVendor")} required error={refused.vendor}
              hint={vendors.data != null && known.length === 0 && !canAddVendor
                ? t("invForm.noVendors") : undefined}
              value={vendorId} rows={pickable}
              onChange={(next) => { setVendorId(next); clear("vendor"); }}
              add={t("pb.addVendor")}
              onAdd={canAddVendor ? () => setAddingVendor(true) : undefined}
            />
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
            {existing?.in_bank && (
              <p className="ds-muted">
                {t("retMatch.bankTitle")}: <BankRowLink row={existing.in_bank} />
                <InfoTip text={t("vendorPaid.inBankTip")} />
              </p>
            )}
          </div>
        </Card>}
        {step === "paper" && (
          <Card>
            <Section title={t("invForm.howIn")}>
              <div className={styles.ways}>
                <Way
                  autoFocus={way !== ""}
                  icon={<BarcodeIcon />} title={t("invForm.byScan")}
                  body={t("invForm.byScanBody")} onClick={() => choose("scan")}
                />
                <Way
                  icon={<PencilIcon />} title={t("invForm.byHand")}
                  body={t("invForm.byHandBody")} onClick={() => choose("hand")}
                />
              </div>
            </Section>
          </Card>
        )}
        {/* Out of sight it hears the scanner all the same: nothing
            scanned is lost. */}
        <div hidden={step === "paper"}>
          <Card>
            {wasVerified && (figuresChanged || !verified) && (
              <div className={styles.note}>
                <Alert tone="info">{t("invForm.movesNothing")}</Alert>
              </div>
            )}
            <InvoiceLines
              key={turned} ref={items}
              view={step === "paper" ? "wait" : step === "scan" ? "scan" : "table"}
              onMany={way === "scan" ? undefined : () => goTo("scan", "scan")}
              vendorId={Number(vendorId) || null} inStock={inStock}
              lines={lines} setLines={changeLines} checked={checked}
              finishing={finishing} onFinishing={setFinishing}
              onWaiting={setScanWaiting} onScan={takeScan} onAdded={added}
            />
          </Card>
        </div>
        {step === "all" && <Card>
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
        </Card>}
        <FormActions
          guard={guard}
          summary={(
            <>
              {error && (
                <div data-save-error tabIndex={-1} className={styles.error}>
                  <Alert tone="error">{error}</Alert>
                </div>
              )}
              {step === "all" ? (
                <InvoiceBar
                  lines={lines} adds={adds} paper={owed} typed={paper}
                  paperBox={paperBox} onPaper={setPaper}
                  onTurn={(line) => changeLines(line.sentBack ? asCameIn(lines, line)
                    : lines.map((l) => (l.key === line.key ? { ...l, sentBack: true } : l)))}
                />
              ) : (step === "scan" || lines.length > 0) && (
                // Back from the scanning: what was scanned is still there.
                <InvoiceCount lines={lines} />
              )}
            </>
          )}
        >
          {step === "paper" ? leave(t("common.cancel")) : step === "scan" ? (
            <>
              {!seenAll && (
                <Button tone="secondary" type="button" onClick={() => goTo("paper")}>
                  {t("common.back")}
                </Button>
              )}
              <Button type="button" busy={lookingUp} onClick={() => { void openTable(); }}>
                {t("invForm.next")}
              </Button>
            </>
          ) : verified && !dirty ? (
            <>
              {toTheScans}
              {leave(t("common.close"))}
            </>
          ) : (
            <>
              {toTheScans}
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
                guard.confirmLeave(() => navigate(
                  `/purchase-invoices/${twin?.invoice_id}`,
                ));
              }}
            >
              {t("invForm.sameYes")}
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
            date: formatDate(counted?.date ?? ""),
          })}
        </p>
      </Modal>
    </PageShell>
  );
}

/** One way to put the items in: a big button that says what it does. */
function Way({ icon, title, body, onClick, autoFocus }: {
  icon: ReactNode; title: string; body: string; onClick: () => void;
  /** Come back to: the button that was pressed is gone. */
  autoFocus?: boolean;
}) {
  return (
    <button type="button" className={styles.way} onClick={onClick} autoFocus={autoFocus}>
      {icon}
      <strong>{title}</strong>
      <span>{body}</span>
    </button>
  );
}
