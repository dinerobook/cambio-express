import type { ScanLookup } from "../api/catalog";
import { t } from "../i18n";

/** Why a scan is not one of an item: no code at all, or the barcode of
 *  the whole box it came in. */
export const scanTrouble = (found: ScanLookup): string =>
  t(found.box_of != null ? "item.scanBox" : "item.scanBad");
