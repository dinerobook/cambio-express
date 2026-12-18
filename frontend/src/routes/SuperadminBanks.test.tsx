import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminBanks from "./SuperadminBanks";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute } from "../test/renderRoute";
import { setCurrentIdentity } from "../lib/auth";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// System → Banks (owner, 2026-12-18, Q28): the banks a store can pick
// in Money services, with their own rules, kept by the superadmin.

const ALL = ["read", "create", "update", "delete"].map((a) => `sa_banks.${a}`);
const SA = {
  user_id: 1, username: "superadmin", full_name: "Owner", role: "superadmin",
  store_id: null, permissions: ALL,
};
const NIZARI = {
  key: "nizari", name: "Nizari Progressive Federal Credit Union",
  accounts: ["Operating account", "MSB account"], transfer_words: ["PC CU TRANSFER"],
  rules: [{ words: "REMOTE DEPOSIT FEE", msb_only: true, on: true },
          { words: "MSB W/D FEE", msb_only: false, on: true }],
  built_in: true, edited: false, stores: 3,
};
const LONE = {
  key: "lone_star", name: "Lone Star CU", accounts: ["MSB account"], transfer_words: [],
  rules: [], built_in: false, edited: true, stores: 0,
};
const URL = "/api/v2/superadmin/banks";

function routes(rows: unknown[] = [NIZARI, LONE]) {
  return {
    [`GET ${URL}`]: { body: { rows } },
    [`POST ${URL}`]: { status: 201, body: { bank: LONE } },
    [`PUT ${URL}/*`]: { body: { bank: NIZARI } },
    [`DELETE ${URL}/*`]: { body: { ok: true } },
  };
}

function open() {
  renderRoute(<SuperadminBanks />, { path: "/superadmin/banks" });
}

beforeEach(() => setCurrentIdentity(SA as never));
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

describe("SuperadminBanks", () => {
  it("lists every bank with its accounts, rules and stores", async () => {
    mockFetch(routes());
    open();
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Banks");
    const row = (await screen.findByText("Nizari Progressive Federal Credit Union")).closest("tr")!;
    expect(row).toHaveTextContent("Built in");
    expect(row).toHaveTextContent("Operating account, MSB account");
    expect(within(row).getAllByRole("cell")[2]).toHaveTextContent("2");
    expect(within(row).getAllByRole("cell")[3]).toHaveTextContent("3");
    // A built-in bank nobody edited has nothing to reset.
    expect(within(row).queryByRole("button", { name: "Reset" })).toBeNull();
  });

  it("adds a bank with its accounts, transfer words and rules", async () => {
    const calls = mockFetch(routes());
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Add a bank" }));
    const d = await screen.findByRole("dialog");
    await userEvent.type(within(d).getByLabelText(/^Bank/), "Lone Star CU");
    await userEvent.type(within(d).getByLabelText(/^Moves between/), "LS XFER");
    await userEvent.click(within(d).getByRole("button", { name: "Add a rule" }));
    await userEvent.type(within(d).getByLabelText("Rule 1 words"), "ANALYSIS CHARGE");
    await userEvent.click(within(d).getByRole("button", { name: "Add a rule" }));
    await userEvent.type(within(d).getByLabelText("Rule 2 words"), "MSB FEE");
    await userEvent.click(within(d).getAllByRole("checkbox", { name: "MSB account only" })[1]);
    await userEvent.click(within(d).getByRole("button", { name: "Add a rule" }));
    await userEvent.click(within(d).getByRole("button", { name: "Remove rule 3" }));
    await userEvent.click(within(d).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, `POST ${URL}`)).toHaveLength(1));
    expect(callsTo(calls, `POST ${URL}`)[0].body).toEqual({
      name: "Lone Star CU", accounts: ["MSB account"], transfer_words: ["LS XFER"],
      rules: [{ words: "ANALYSIS CHARGE", msb_only: false }, { words: "MSB FEE", msb_only: true }],
    });
  });

  it("edits a bank and shows a refusal in the popup", async () => {
    const calls = mockFetch({
      ...routes(),
      [`PUT ${URL}/*`]: { status: 422, body: { detail: "The rule 'FEE' is listed twice." } },
    });
    open();
    const row = (await screen.findByText("Nizari Progressive Federal Credit Union")).closest("tr")!;
    await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
    const d = await screen.findByRole("dialog");
    expect(within(d).getByLabelText("Rule 1 words")).toHaveValue("REMOTE DEPOSIT FEE");
    expect(within(d).getAllByRole("checkbox", { name: "MSB account only" })[0]).toBeChecked();
    await userEvent.click(within(d).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, `PUT ${URL}/nizari`)).toHaveLength(1));
    expect(await within(d).findByText("The rule 'FEE' is listed twice.")).toBeInTheDocument();
  });

  it("resets an edited built-in bank and deletes an added one, after a confirm", async () => {
    const calls = mockFetch(routes([{ ...NIZARI, edited: true }, LONE]));
    open();
    const niz = (await screen.findByText("Nizari Progressive Federal Credit Union")).closest("tr")!;
    expect(niz).toHaveTextContent("Built in, edited");
    await userEvent.click(within(niz).getByRole("button", { name: "Reset" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Reset" }));
    await waitFor(() => expect(callsTo(calls, `DELETE ${URL}/nizari`)).toHaveLength(1));
    const lone = screen.getByText("Lone Star CU").closest("tr")!;
    await userEvent.click(within(lone).getByRole("button", { name: "Delete" }));
    expect(callsTo(calls, `DELETE ${URL}/lone_star`)).toHaveLength(0);
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, `DELETE ${URL}/lone_star`)).toHaveLength(1));
  });

  it("a bank a store picked: the refusal shows in the confirm", async () => {
    mockFetch({
      ...routes(),
      [`DELETE ${URL}/*`]: { status: 409, body: { detail: "A store uses this bank." } },
    });
    open();
    const lone = (await screen.findByText("Lone Star CU")).closest("tr")!;
    await userEvent.click(within(lone).getByRole("button", { name: "Delete" }));
    const d = await screen.findByRole("dialog");
    await userEvent.click(within(d).getByRole("button", { name: "Delete" }));
    expect(await within(d).findByText("A store uses this bank.")).toBeInTheDocument();
  });

  it("view only: no Add, Edit, Reset or Delete", async () => {
    setCurrentIdentity({ ...SA, role: "staff", permissions: ["sa_banks.read"] } as never);
    mockFetch(routes([{ ...NIZARI, edited: true }, LONE]));
    open();
    const row = (await screen.findByText("Lone Star CU")).closest("tr")!;
    expect(screen.queryByRole("button", { name: "Add a bank" })).toBeNull();
    expect(within(row).queryByRole("button")).toBeNull();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    mockFetch(routes());
    open();
    await screen.findByText("Lone Star CU");
    expect(englishLeftovers(document.body, ["banks."])).toEqual([]);
  });
});
