import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AddressFields } from "./AddressFields";
import { setLanguage } from "../i18n";
import {
  addressBody, addressErrors, EMPTY_ADDRESS, formatAddress, US_STATES,
  type AddressParts,
} from "../lib/address";
import { englishLeftovers } from "../test/i18n";

// The one address block (owner, 2026-12-07: the US standard on the
// user and the store). Pinned: the five parts with the browser's
// autofill names, the USPS state list, the checks the server repeats
// (api/Core/Address.py), the one-line form, and Spanish.

afterEach(() => { setLanguage("en"); });

describe("AddressFields", () => {
  it("draws line 1, line 2, city, state and ZIP with autofill names", async () => {
    const onChange = vi.fn();
    render(<AddressFields value={EMPTY_ADDRESS} onChange={onChange} />);
    const auto: Record<string, string> = {
      "Address line 1": "address-line1",
      "Address line 2": "address-line2",
      City: "address-level2",
      State: "address-level1",
      "ZIP code": "postal-code",
    };
    for (const [label, name] of Object.entries(auto)) {
      expect(screen.getByLabelText(new RegExp(`^${label}`))).toHaveAttribute("autocomplete", name);
    }
    // Every USPS code is offered, plus "Pick a state".
    expect(screen.getAllByRole("option")).toHaveLength(US_STATES.length + 1);
    await userEvent.selectOptions(screen.getByLabelText(/^State/), "TX");
    expect(onChange).toHaveBeenLastCalledWith({ ...EMPTY_ADDRESS, state: "TX" }, "state");
  });

  it("can leave line 2 out and shows each part's error", () => {
    render(
      <AddressFields
        value={EMPTY_ADDRESS} onChange={() => {}} line2={false}
        errors={{ zip_code: "Enter a 5-digit ZIP code, or ZIP+4 (12345-6789)." }}
      />,
    );
    expect(screen.queryByLabelText(/^Address line 2/)).not.toBeInTheDocument();
    expect(screen.getByText("Enter a 5-digit ZIP code, or ZIP+4 (12345-6789).")).toBeInTheDocument();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    render(<AddressFields value={EMPTY_ADDRESS} onChange={() => {}} />);
    expect(screen.getByLabelText(/^Dirección, línea 1/)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Código postal/)).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["address."])).toEqual([]);
  });
});

describe("lib/address", () => {
  const full: AddressParts = {
    address: " 123 Main St ", address_line2: "Ste 4", city: "Houston",
    state: "tx", zip_code: "77001",
  };

  it("checks a state and a ZIP the way the server does", () => {
    expect(addressErrors(EMPTY_ADDRESS)).toEqual({});
    expect(addressErrors(full)).toEqual({});
    expect(addressErrors({ ...full, zip_code: "77001-1234" })).toEqual({});
    expect(addressErrors({ ...full, zip_code: "770011234" })).toEqual({});
    expect(addressErrors({ ...full, state: "ZZ", zip_code: "7700" })).toEqual({
      state: "Pick a US state.",
      zip_code: "Enter a 5-digit ZIP code, or ZIP+4 (12345-6789).",
    });
  });

  it("trims what it sends and writes one line", () => {
    expect(addressBody(full)).toEqual({
      address: "123 Main St", address_line2: "Ste 4", city: "Houston",
      state: "TX", zip_code: "77001",
    });
    expect(formatAddress(addressBody(full))).toBe("123 Main St, Ste 4, Houston, TX 77001");
    // An address saved before the split is line 1 only.
    expect(formatAddress({ address: "12 Elm St, Austin TX" })).toBe("12 Elm St, Austin TX");
  });
});
