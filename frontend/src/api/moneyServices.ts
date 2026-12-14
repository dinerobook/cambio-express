// Store settings → Money services (`/admin/money-services`): the
// company roster and what each company handles, the transfer form's
// countries, the federal tax rate and the transfer receipt. Its own
// box, `money_services` (View / Edit).

import { useQuery } from "@tanstack/react-query";

import { api } from "./../lib/api";
import { canDo } from "./../lib/access";
import { getCurrentIdentity } from "./../lib/auth";
import type { components } from "./openapi";

export type MoneyServicesSettings = components["schemas"]["MoneyServicesSettings"];
export type MoneyServicesUpdate = components["schemas"]["MoneyServicesUpdateRequest"];
export type MoneyServicesResponse = components["schemas"]["MoneyServicesResponse"];
export type CompanyServices = components["schemas"]["CompanyServices"];

export const MONEY_SERVICES_KEY = ["admin", "money-services"] as const;

/** The services a company can be switched off for, in the order the
 *  popup and the list show them. Money orders keep their own switch
 *  (`money_orders`) and come last. */
export const COMPANY_SERVICE_KEYS = [
  "transfer", "bill_payment", "top_up", "recharge",
] as const satisfies readonly (keyof CompanyServices)[];

export const ALL_SERVICES_ON: CompanyServices = {
  transfer: true, bill_payment: true, top_up: true, recharge: true,
};

export function useMoneyServices() {
  const identity = getCurrentIdentity();
  return useQuery<MoneyServicesResponse>({
    enabled: identity?.store_id != null && canDo("money_services.read"),
    queryKey: [...MONEY_SERVICES_KEY, identity?.store_id],
    queryFn: () => api<MoneyServicesResponse>("/api/v2/admin/money-services"),
  });
}

/** Saves only the fields sent: the company popup sends the roster,
 *  the Transfers card its own fields. */
export async function updateMoneyServices(
  body: MoneyServicesUpdate,
): Promise<MoneyServicesResponse> {
  return api<MoneyServicesResponse>(
    "/api/v2/admin/money-services",
    { method: "PUT", json: body },
  );
}
