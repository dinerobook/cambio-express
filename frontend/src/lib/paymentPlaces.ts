import type { StoreBookPaymentPlace } from "../api/storebook";
import type { MessageKey } from "../i18n";

// Where the money of one register payment type goes, in the order the
// Payment types tab and its "Add payment type" popup offer them: what
// every store has first, "not on the sheet" last. The rules are the
// server's (`api/Modules/StoreBook/Services/payment_types.py`).
export const PAYMENT_PLACES: readonly StoreBookPaymentPlace[] = [
  "cash", "card", "pump", "ebt", "house", "loyalty", "own", "none",
];

/** The choice in the picker. */
export const placeOption = (place: StoreBookPaymentPlace): MessageKey =>
  `pay.place.${place}`;

/** One sentence under it: what that does to the Daily book. */
export const placeNote = (place: StoreBookPaymentPlace): MessageKey =>
  `pay.note.${place}`;
