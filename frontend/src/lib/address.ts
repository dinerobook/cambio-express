// A US postal address, the one shape the app uses (owner, 2026-12-07:
// "address wala kardo jo usa ka standard ha dono per karna user aur
// store dono per"). USPS Publication 28 and the web's autofill names:
// line 1, line 2 (optional), city, state (2-letter code), ZIP (5 digits
// or ZIP+4). `address` is line 1 (it held the whole address before).
// The server keeps the same rules: api/Core/Address.py. Drawn by
// components/AddressFields.tsx.
import { t } from "../i18n";

export interface AddressParts {
  address: string;
  address_line2: string;
  city: string;
  state: string;
  zip_code: string;
}
export type AddressKey = keyof AddressParts;

export const ADDRESS_KEYS: AddressKey[] = [
  "address", "address_line2", "city", "state", "zip_code",
];

export const EMPTY_ADDRESS: AddressParts = {
  address: "", address_line2: "", city: "", state: "", zip_code: "",
};

/** USPS codes: the 50 states, DC and the inhabited territories (the
 *  same list as the server's `US_STATES`). Names are proper nouns. */
export const US_STATES: ReadonlyArray<readonly [string, string]> = [
  ["AL", "Alabama"], ["AK", "Alaska"], ["AZ", "Arizona"], ["AR", "Arkansas"],
  ["CA", "California"], ["CO", "Colorado"], ["CT", "Connecticut"],
  ["DE", "Delaware"], ["DC", "District of Columbia"], ["FL", "Florida"],
  ["GA", "Georgia"], ["HI", "Hawaii"], ["ID", "Idaho"], ["IL", "Illinois"],
  ["IN", "Indiana"], ["IA", "Iowa"], ["KS", "Kansas"], ["KY", "Kentucky"],
  ["LA", "Louisiana"], ["ME", "Maine"], ["MD", "Maryland"],
  ["MA", "Massachusetts"], ["MI", "Michigan"], ["MN", "Minnesota"],
  ["MS", "Mississippi"], ["MO", "Missouri"], ["MT", "Montana"],
  ["NE", "Nebraska"], ["NV", "Nevada"], ["NH", "New Hampshire"],
  ["NJ", "New Jersey"], ["NM", "New Mexico"], ["NY", "New York"],
  ["NC", "North Carolina"], ["ND", "North Dakota"], ["OH", "Ohio"],
  ["OK", "Oklahoma"], ["OR", "Oregon"], ["PA", "Pennsylvania"],
  ["RI", "Rhode Island"], ["SC", "South Carolina"], ["SD", "South Dakota"],
  ["TN", "Tennessee"], ["TX", "Texas"], ["UT", "Utah"], ["VT", "Vermont"],
  ["VA", "Virginia"], ["WA", "Washington"], ["WV", "West Virginia"],
  ["WI", "Wisconsin"], ["WY", "Wyoming"],
  ["AS", "American Samoa"], ["GU", "Guam"],
  ["MP", "Northern Mariana Islands"], ["PR", "Puerto Rico"],
  ["VI", "U.S. Virgin Islands"],
];

const STATE_CODES = new Set(US_STATES.map(([code]) => code));
const ZIP = /^\d{5}(-?\d{4})?$/;

/** The parts of any object that carries them (a row from the API, a
 *  form's draft), blanks for the missing ones. */
export function addressOf(src: Partial<Record<AddressKey, string | null | undefined>>): AddressParts {
  return {
    address: src.address ?? "",
    address_line2: src.address_line2 ?? "",
    city: src.city ?? "",
    state: src.state ?? "",
    zip_code: src.zip_code ?? "",
  };
}

/** The parts trimmed, ready to send. */
export function addressBody(parts: AddressParts): AddressParts {
  return {
    address: parts.address.trim(),
    address_line2: parts.address_line2.trim(),
    city: parts.city.trim(),
    state: parts.state.trim().toUpperCase(),
    zip_code: parts.zip_code.trim(),
  };
}

/** The same check the server makes: every part is optional, a state
 *  must be on the USPS list and a ZIP 5 or 9 digits. */
export function addressErrors(parts: AddressParts): Partial<Record<AddressKey, string>> {
  const out: Partial<Record<AddressKey, string>> = {};
  const state = parts.state.trim().toUpperCase();
  if (state && !STATE_CODES.has(state)) out.state = t("address.stateBad");
  const zip = parts.zip_code.replace(/\s/g, "");
  if (zip && !ZIP.test(zip)) out.zip_code = t("address.zipBad");
  return out;
}

/** One line, the way an envelope reads: "123 Main St, Ste 4, Houston,
 *  TX 77001". Empty parts drop out. */
export function formatAddress(parts: Partial<Record<AddressKey, string | null | undefined>>): string {
  const p = addressOf(parts);
  const last = [p.state, p.zip_code].filter((x) => x.trim()).join(" ");
  return [p.address, p.address_line2, p.city, last]
    .map((x) => x.trim()).filter(Boolean).join(", ");
}
