// One employee's HR record as the Add popup and the employee's page
// edit it (components/EmployeeFields.tsx).

import {
  addressBody, addressErrors, type AddressKey, type AddressParts,
} from "./address";

export interface EmployeeDraft {
  name: string;
  is_active: boolean;
  hourly_rate: number;
  hired_on: string;
  date_of_birth: string;
  email: string;
  phone: string;
  // The US address (lib/address.ts), the same five parts as a login;
  // the record calls line 1 `address_line1`.
  address_line1: string;
  address_line2: string;
  city: string;
  state: string;
  zip_code: string;
  payroll_schedule: string;
  /** In payroll: the switch over the pay boxes. */
  payroll_enabled: boolean;
}

export const BLANK_EMPLOYEE: EmployeeDraft = {
  name: "", is_active: true, hourly_rate: 0,
  hired_on: "", date_of_birth: "", email: "", phone: "",
  address_line1: "", address_line2: "", city: "", state: "", zip_code: "",
  payroll_schedule: "", payroll_enabled: true,
};

type RecordAddressKey = "address_line1" | "address_line2" | "city" | "state" | "zip_code";

/** The draft's address as the shared `<AddressFields>` holds it. */
export function draftAddress(d: EmployeeDraft): AddressParts {
  return {
    address: d.address_line1, address_line2: d.address_line2,
    city: d.city, state: d.state, zip_code: d.zip_code,
  };
}

/** The record's name for one part of `<AddressFields>`. */
export function recordAddressKey(key: AddressKey): RecordAddressKey {
  return key === "address" ? "address_line1" : key;
}

/** The address parts to send, trimmed (the server checks them again). */
export function draftAddressBody(d: EmployeeDraft): Pick<EmployeeDraft, RecordAddressKey> {
  const a = addressBody(draftAddress(d));
  return {
    address_line1: a.address, address_line2: a.address_line2,
    city: a.city, state: a.state, zip_code: a.zip_code,
  };
}

/** The same check the server makes on the address. */
export function draftAddressErrors(d: EmployeeDraft): Partial<Record<AddressKey, string>> {
  return addressErrors(draftAddress(d));
}
