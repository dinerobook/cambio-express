import { useSessionStatus } from "../api/account";
import { hasPermission } from "./permissions";

function usePurchasesOn(): boolean {
  const features = useSessionStatus().data?.features;
  return Boolean(features?.includes("module_price_book"));
}

/** Purchases is on, and this person may look at it. */
export function useSeesInvoices(): boolean {
  const on = usePurchasesOn();
  return on && hasPermission("purchases", "read");
}

/** May this person take a bank row off its invoice? With Purchases off
 *  it is a row like any other. */
export function useMayLeaveInvoice(): boolean {
  const on = usePurchasesOn();
  return !on || hasPermission("purchases", "update");
}

/** May this person say which vendor's invoice a bank row paid? Only
 *  with Purchases on, and with the box that changes an invoice: a yes
 *  marks it paid, an Undo takes that back. */
export function useCanJoinInvoices(): boolean {
  return useSeesInvoices()
    && hasPermission("bank_sync", "update") && hasPermission("purchases", "update");
}
