import { useSessionStatus } from "../api/account";

// How a vendor was paid, as it is typed (components/PaymentFields) and
// as the server is told.

/** "" = paid before anybody was asked how. */
export type PaidHow = "" | "open" | "cash" | "check" | "bank";

export interface Payment {
  how: PaidHow;
  checkNumber: string;
  /** The register's cash: the Daily book's Purchases already hold that
   *  money, so the Retail P&L counts it once. */
  fromRegister: boolean;
  paidOn: string;
}

/** What the server is told about a payment. "" is left as it is. */
export function paymentBody(p: Payment, hasDailyBook: boolean) {
  const paid = p.how !== "open";
  return {
    status: paid ? "paid" : "open",
    paid_how: p.how === "open" || p.how === "" ? null : p.how,
    paid_on: paid && p.paidOn ? p.paidOn : null,
    check_number: p.how === "check" ? p.checkNumber.trim() : "",
    paid_from_register: hasDailyBook && p.how === "cash" && p.fromRegister,
  };
}

/** Only a store with the Daily book has the register's cash in it. */
export function useHasDailyBook(): boolean {
  const features = useSessionStatus().data?.features;
  return features === undefined || features.includes("module_day_close");
}
