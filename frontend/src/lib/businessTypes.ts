import type { MessageKey } from "../i18n";

/** Which kind of business a store is. It drives the module defaults
 *  (`module_money_services` and the rest) through the feature-flag
 *  bundles. One list for every store form: the platform's Add / Edit
 *  store popup (`StoreFormModal`) and the owner's add-a-store view in
 *  `SwitchStoreModal`. */
export const BUSINESS_TYPE_OPTIONS: { value: string; label: MessageKey }[] = [
  { value: "cstore",      label: "switchStore.typeCstore" },
  { value: "gas_station", label: "switchStore.typeGasStation" },
  { value: "grocery",     label: "switchStore.typeGrocery" },
  { value: "msb_hybrid",  label: "switchStore.typeMsbHybrid" },
];
