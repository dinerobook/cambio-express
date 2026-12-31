import { useSessionStatus } from "../api/account";
import { MONEY_SERVICES_MODULE } from "./storeModules";

/** Whether the store has Money services: a shop without them is shown
 *  no word of theirs (owner, 2026-12-30: two modules, nothing mixed).
 *  Yes until the store's modules are known, so a money services store
 *  never sees its own words come and go. */
export function useHasMsb(): boolean {
  const features = useSessionStatus().data?.features;
  return !features || features.includes(MONEY_SERVICES_MODULE);
}
