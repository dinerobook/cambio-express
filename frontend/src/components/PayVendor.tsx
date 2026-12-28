import { useState } from "react";

import {
  payInvoices, useUnpaidInvoices, type InvoiceRow, type VendorOwed,
} from "../api/catalog";
import { apiErrorMessage } from "../lib/api";
import { formatDate, isIsoDay, todayIso } from "../lib/datetime";
import { fmtMoney2, fmtNumber } from "../lib/formatters";
import { paymentBody, useHasDailyBook, type Payment } from "../lib/invoicePayment";
import { cents } from "../lib/itemPrice";
import { PaymentFields } from "./PaymentFields";
import {
  Alert, Button, Checkbox, ErrorState, Loading, Modal, ModalActions,
} from "./ui";
import styles from "./PayVendor.module.css";
import { t, useT } from "../i18n";

/** "Pay Coca-Cola": one payment for the invoices ticked. A store pays a
 *  vendor's week with one check, and what went back comes off it. When
 *  more went back than came in, the vendor pays the store. */
export function PayVendor({ vendor, only, onClose, onPaid }: {
  vendor: Pick<VendorOwed, "vendor_id" | "vendor_name" | "total">;
  /** The one that is ticked when it opens; not given = all of them. */
  only?: number;
  onClose: () => void;
  onPaid: (ids: number[]) => void;
}) {
  useT(); // re-render on a language switch
  const unpaid = useUnpaidInvoices(vendor.vendor_id);
  return (
    <Modal
      open onClose={onClose}
      title={t(vendor.total < 0 ? "inv.vendorOwesYou" : "inv.payVendor",
        { vendor: vendor.vendor_name })}
    >
      {unpaid.data ? (
        <PayForm
          rows={unpaid.data.rows} all={unpaid.data.total} only={only}
          onClose={onClose} onPaid={onPaid}
          onRefused={() => { void unpaid.refetch(); }}
        />
      ) : unpaid.isError ? (
        <ErrorState
          message={t("inv.loadFailed")}
          onRetry={() => { void unpaid.refetch(); }}
        />
      ) : <Loading />}
    </Modal>
  );
}

function PayForm({ rows, all, only, onClose, onPaid, onRefused }: {
  rows: InvoiceRow[];
  only: number | undefined;
  /** How many there are; the oldest due come first, a page of them. */
  all: number;
  onClose: () => void;
  onPaid: (ids: number[]) => void;
  /** The list may be an old one: paid or corrected by somebody else. */
  onRefused: () => void;
}) {
  const hasDailyBook = useHasDailyBook();
  const [left, setLeft] = useState<ReadonlySet<number>>(() => new Set(
    only == null ? [] : rows.map((inv) => inv.id).filter((id) => id !== only),
  ));
  const [payment, setPayment] = useState<Payment>({
    how: "check", checkNumber: "", fromRegister: true, paidOn: todayIso(),
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ticked = rows.filter((inv) => !left.has(inv.id));
  const total = cents(ticked.reduce((sum, inv) => sum + inv.total, 0));
  const toUs = total < 0;
  const dated = isIsoDay(payment.paidOn);

  async function save() {
    setBusy(true);
    setError(null);
    const ids = ticked.map((inv) => inv.id);
    const { check_number, paid_from_register } = paymentBody(payment, hasDailyBook);
    try {
      await payInvoices({
        invoice_ids: ids, paid_on: payment.paidOn, check_number, paid_from_register, total,
        paid_how: payment.how === "cash" || payment.how === "bank" ? payment.how : "check",
      });
      onPaid(ids);
    } catch (err) {
      setError(apiErrorMessage(err, t("inv.payFailed")));
      setBusy(false);
      onRefused();
    }
  }

  return (
    <form
      className="ds-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && ticked.length > 0 && dated) void save();
      }}
    >
      <div className={styles.invoices}>
        {rows.map((inv) => (
          <div key={inv.id} className={styles.invoice}>
            <Checkbox
              checked={!left.has(inv.id)}
              onChange={(on) => setLeft((cur) => {
                const next = new Set(cur);
                if (on) next.delete(inv.id); else next.add(inv.id);
                return next;
              })}
            >
              <strong>{inv.invoice_number}</strong>{" "}
              <span className="ds-muted">
                {formatDate(inv.invoice_date)}
                {inv.total < 0 && ` · ${t("bought.sentBack")}`}
              </span>
            </Checkbox>
            <span className="ds-mono">{fmtMoney2(inv.total)}</span>
          </div>
        ))}
      </div>
      {all > rows.length && (
        <p className={`ds-muted ${styles.note}`}>
          {t("inv.paySome", { shown: fmtNumber(rows.length), all: fmtNumber(all) })}
        </p>
      )}
      <PaymentFields
        value={payment} ways={["check", "cash", "bank"]}
        question={t(toUs ? "inv.howGotBack" : "inv.howPay")}
        onChange={(change) => setPayment((cur) => ({ ...cur, ...change }))}
        dateError={dated ? undefined : t("invForm.dateNeeded")}
      />
      <p className={styles.total}>
        <span>{t("inv.colTotal")}</span>
        <strong className="ds-mono">{fmtMoney2(total)}</strong>
      </p>
      {toUs && <p className={`ds-muted ${styles.note}`}>{t("inv.takeOffNext")}</p>}
      {error && <Alert tone="error">{error}</Alert>}
      <ModalActions>
        <Button tone="secondary" type="button" onClick={onClose}>{t("common.cancel")}</Button>
        <Button type="submit" busy={busy} disabled={busy || ticked.length === 0 || !dated}>
          {ticked.length > 0
            ? t(toUs ? "inv.saveGotBack" : "inv.savePaid", { amount: fmtMoney2(Math.abs(total)) })
            : t("inv.tickOne")}
        </Button>
      </ModalActions>
    </form>
  );
}
