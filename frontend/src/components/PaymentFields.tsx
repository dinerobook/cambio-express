import type { ReactNode } from "react";

import { useHasDailyBook, type PaidHow, type Payment } from "../lib/invoicePayment";
import { BankIcon, CashIcon, CheckIcon, NotPaidIcon } from "./InvoiceIcons";
import { DateInput, Field, Input, SegmentedControl, Select } from "./ui";
import styles from "./PaymentFields.module.css";
import { t, useT, type MessageKey } from "../i18n";

// How a vendor was paid: on the invoice (routes/PurchaseInvoiceForm)
// and for several at once (PayVendor). Cash asks which cash, a check
// its number, and every payment its day.

const WAYS: Record<Exclude<PaidHow, "">, { label: MessageKey; icon: ReactNode }> = {
  open: { label: "inv.notPaidYet", icon: <NotPaidIcon /> },
  cash: { label: "inv.cash", icon: <CashIcon /> },
  check: { label: "inv.check", icon: <CheckIcon /> },
  bank: { label: "inv.bank", icon: <BankIcon /> },
};

export function PaymentFields({ value, onChange, ways, question, dateError }: {
  value: Payment;
  onChange: (change: Partial<Payment>) => void;
  ways: Exclude<PaidHow, "">[];
  question: string;
  dateError?: string;
}) {
  useT(); // re-render on a language switch
  const hasDailyBook = useHasDailyBook();
  const { how } = value;
  return (
    <div className={styles.row}>
      <div role="group" aria-label={question} className={styles.ways}>
        <span className="ds-field__label" aria-hidden="true">{question}</span>
        <SegmentedControl<PaidHow>
          aria-label={question} fullWidth value={how}
          onChange={(next) => onChange({ how: next })}
          options={ways.map((way) => ({
            value: way, label: t(WAYS[way].label), icon: WAYS[way].icon,
          }))}
        />
      </div>
      {how !== "open" && (
        <div className={styles.boxes}>
          {how === "check" && (
            <Field label={t("inv.checkNumberOptional")}>
              <Input
                type="text" inputMode="numeric" value={value.checkNumber}
                maxLength={40} autoComplete="off"
                onChange={(e) => onChange({ checkNumber: e.target.value })}
              />
            </Field>
          )}
          {how === "cash" && hasDailyBook && (
            <Field label={t("inv.whichCash")} tip={t("inv.whichCashTip")}>
              <Select
                value={value.fromRegister ? "register" : "other"}
                onChange={(e) => onChange({ fromRegister: e.target.value === "register" })}
              >
                <option value="register">{t("inv.fromRegister")}</option>
                <option value="other">{t("inv.otherCash")}</option>
              </Select>
            </Field>
          )}
          <Field label={t("invForm.paidOn")} error={dateError}>
            <DateInput
              value={value.paidOn}
              onChange={(e) => onChange({ paidOn: e.target.value })}
            />
          </Field>
        </div>
      )}
    </div>
  );
}
