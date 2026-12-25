import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Lottery from "./Lottery";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { signInAs } from "../test/renderRoute";
import { clickRowAction, rowActionNames } from "../test/rowActions";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Lottery is cash: a closing count decides tickets sold and the
// lottery money in the drawer. Pinned here:
//   - Day close: one "Save all counts" sends every changed whole-number
//     count for that day; a refused one names its pack; typed counts
//     ask before another day drops them.
//   - An uncounted pack is flagged in the KPI strip.
//   - Packs: settle / return ask first with the day it happened; the
//     row opens the pack (bin / opening ticket until it is counted);
//     Receive can put the pack on sale and keep going.
//   - Games: the row opens the game; price and pack size lock once
//     counted.
//   - Delete (a pack, a game) needs lottery.delete, off by default, asks
//     first, and shows the server's reason in its dialog.
//   - Without the right the controls are not shown.

const recordLotteryCount = vi.fn();
const createLotteryGame = vi.fn();
const settleLotteryPack = vi.fn();
const returnLotteryPack = vi.fn();
const reopenLotteryPack = vi.fn();
const updateLotteryGame = vi.fn();
const deleteLotteryGame = vi.fn();
const deleteLotteryPack = vi.fn();
const updateLotteryPack = vi.fn();
const receiveLotteryPack = vi.fn();
const activateLotteryPack = vi.fn();
const useLotteryDay = vi.fn();
const useLotteryPacks = vi.fn();
const useLotteryGames = vi.fn();
const useLotterySheet = vi.fn();

const daySummary = {
  date: "2026-10-07",
  total_sold: 12,
  total_value: 60,
  uncounted_active_packs: 1,
  rows: [
    {
      pack_id: 5, bin_number: "3", game_number: "2417", game_name: "Lucky 7s",
      pack_number: "0012345", ticket_price: 5, previous_reference: 10,
      closing_ticket: 22, counted: true, sold: 12, value: 60, open: true,
    },
    {
      pack_id: 6, bin_number: "4", game_number: "2500", game_name: "Cash Blast",
      pack_number: "0099999", ticket_price: 2, previous_reference: 0,
      closing_ticket: null, counted: false, sold: 0, value: 0, open: true,
    },
  ],
};

vi.mock("../api/lottery", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/lottery")>();
  return {
    ...real,
    recordLotteryCount: (...a: unknown[]) => recordLotteryCount(...a),
    createLotteryGame: (...a: unknown[]) => createLotteryGame(...a),
    settleLotteryPack: (...a: unknown[]) => settleLotteryPack(...a),
    returnLotteryPack: (...a: unknown[]) => returnLotteryPack(...a),
    reopenLotteryPack: (...a: unknown[]) => reopenLotteryPack(...a),
    updateLotteryGame: (...a: unknown[]) => updateLotteryGame(...a),
    deleteLotteryGame: (...a: unknown[]) => deleteLotteryGame(...a),
    deleteLotteryPack: (...a: unknown[]) => deleteLotteryPack(...a),
    updateLotteryPack: (...a: unknown[]) => updateLotteryPack(...a),
    receiveLotteryPack: (...a: unknown[]) => receiveLotteryPack(...a),
    activateLotteryPack: (...a: unknown[]) => activateLotteryPack(...a),
    useLotteryDay: (day: string) => useLotteryDay(day),
    useLotteryGames: () => useLotteryGames(),
    useLotteryPacks: (status?: string) => useLotteryPacks(status),
    useLotterySheet: (day: string) => useLotterySheet(day),
  };
});

const ok = <T,>(data: T) => ({
  data, isLoading: false, isError: false, refetch: vi.fn(),
});
// Stable per-day objects: a new object per render would look like a
// refetch.
const DAY_CACHE = new Map<string, unknown>();

const GAME = {
  id: 1, game_number: "2417", name: "Lucky 7s", ticket_price: 5,
  tickets_per_pack: 100, has_counts: false,
};

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  DAY_CACHE.clear();
  useLotteryDay.mockReset().mockImplementation((day: string) => {
    if (!DAY_CACHE.has(day)) DAY_CACHE.set(day, ok({ ...daySummary, date: day }));
    return DAY_CACHE.get(day);
  });
  useLotteryGames.mockReset().mockReturnValue(ok({ games: [] }));
  useLotteryPacks.mockReset().mockReturnValue(ok({ packs: [] }));
  for (const fn of [
    recordLotteryCount, createLotteryGame, settleLotteryPack, returnLotteryPack,
    reopenLotteryPack, deleteLotteryGame, deleteLotteryPack,
    updateLotteryGame, updateLotteryPack, receiveLotteryPack, activateLotteryPack,
  ]) fn.mockReset().mockResolvedValue({});
  // One object per day, like the query cache: a new one per render
  // would look like a fresh answer every time.
  const sheets = new Map<string, unknown>();
  useLotterySheet.mockReset().mockImplementation((day: string) => {
    if (!sheets.has(day)) sheets.set(day, ok({
      date: day, saved: false,
      values: { online_sales: 0, net_cashes: 0, inst_cashes: 0, settlements: 0, adjustments: 0, commissions: 0 },
      settlements_register: null, rows: [], balance_cents: 0, over_short_cents: 0, updated_at: null,
    }));
    return sheets.get(day);
  });
});

/** The page opens on the Day sheet tab; these tests start on Day close. */
function renderPage() {
  const view = renderSheet();
  fireEvent.click(screen.getByRole("tab", { name: /^(Day close|Cierre del día)$/ }));
  return view;
}

function renderSheet() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter>
          <Lottery />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

async function openTab(name: string) {
  await userEvent.click(screen.getByRole("tab", { name }));
}

describe("Lottery day close", () => {
  it("shows the day's totals and flags the uncounted pack", () => {
    renderPage();
    expect(screen.getByText("Lottery total").parentElement).toHaveTextContent("$60.00");
    expect(screen.getByText("Tickets sold").parentElement).toHaveTextContent("12");
    expect(screen.getByText("Uncounted packs").parentElement).toHaveTextContent("1");
    // The uncounted pack's row is shown with an empty count box.
    expect(screen.getByLabelText("Closing count for pack 0099999")).toHaveValue("");
  });

  it("has one Save for every pack, enabled only by a changed whole number", async () => {
    renderPage();
    expect(screen.getAllByRole("button", { name: "Save all counts" })).toHaveLength(1);
    const save = screen.getByRole("button", { name: "Save all counts" });
    const input = screen.getByLabelText("Closing count for pack 0012345");
    expect(save).toBeDisabled();              // unchanged
    await userEvent.clear(input);
    await userEvent.type(input, "-3");
    expect(save).toBeDisabled();              // not a whole number
    expect(screen.getByText(/whole number, 0 or more/)).toBeInTheDocument();
    await userEvent.clear(input);
    await userEvent.type(input, "25");
    expect(save).toBeEnabled();
  });

  it("shows what a typed count sells before Save", async () => {
    renderPage();
    const row = screen.getByLabelText("Closing count for pack 0099999").closest("tr") as HTMLElement;
    expect(within(row).getAllByText("—")).toHaveLength(2);
    await userEvent.type(screen.getByLabelText("Closing count for pack 0099999"), "7");
    // 7 − 0 previous = 7 tickets at $2.00.
    expect(within(row).getByText("7", { selector: "td" })).toBeInTheDocument();
    expect(within(row).getByText("$14.00")).toBeInTheDocument();
  });

  it("saves every changed count as a number for the chosen day", async () => {
    renderPage();
    await userEvent.clear(screen.getByLabelText("Closing count for pack 0012345"));
    await userEvent.type(screen.getByLabelText("Closing count for pack 0012345"), "30");
    await userEvent.type(screen.getByLabelText("Closing count for pack 0099999"), "7");
    await userEvent.click(screen.getByRole("button", { name: "Save all counts" }));
    await waitFor(() => expect(recordLotteryCount).toHaveBeenCalledTimes(2));
    const [day, body] = recordLotteryCount.mock.calls[0];
    expect(day).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(body).toEqual({ pack_id: 5, closing_ticket: 30 });
    expect(recordLotteryCount.mock.calls[1][1]).toEqual({ pack_id: 6, closing_ticket: 7 });
    expect(await screen.findByText("Counts saved.")).toBeInTheDocument();
  });

  it("names the pack whose count the server refused and keeps it typed", async () => {
    recordLotteryCount.mockRejectedValue(
      new ApiError(409, "That day is locked.", null),
    );
    renderPage();
    const input = screen.getByLabelText("Closing count for pack 0099999");
    await userEvent.type(input, "7");
    await userEvent.click(screen.getByRole("button", { name: "Save all counts" }));
    expect(await screen.findByText("Pack 0099999: That day is locked.")).toBeInTheDocument();
    expect(input).toHaveValue("7");
  });

  it("hides Save from someone who cannot record counts", () => {
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: ["lottery.read"],
    });
    renderPage();
    expect(screen.queryByRole("button", { name: "Save all counts" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Closing count for pack 0099999")).toBeDisabled();
  });
});

describe("Lottery day close — date switch", () => {
  function nextDay() {
    DAY_CACHE.set("2026-10-08", ok({
      ...daySummary, date: "2026-10-08",
      rows: daySummary.rows.map((r) => ({
        ...r, closing_ticket: null, counted: false, previous_reference: 22,
      })),
    }));
  }

  it("asks before another day drops typed counts, and does not carry them over", async () => {
    renderPage();
    const input = screen.getByLabelText("Closing count for pack 0012345");
    await userEvent.clear(input);
    await userEvent.type(input, "30");
    nextDay();
    fireEvent.change(screen.getByLabelText("Count date"), {
      target: { value: "2026-10-08" },
    });
    const dialog = await screen.findByRole("dialog", { name: "Discard unsaved changes?" });
    // Keep editing: still the same day, the count still typed.
    await userEvent.click(within(dialog).getByRole("button", { name: "Keep editing" }));
    expect(screen.getByLabelText("Closing count for pack 0012345")).toHaveValue("30");

    fireEvent.change(screen.getByLabelText("Count date"), {
      target: { value: "2026-10-08" },
    });
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Leave" }));
    await waitFor(() =>
      expect(useLotteryDay).toHaveBeenLastCalledWith("2026-10-08"));
    expect(screen.getByLabelText("Closing count for pack 0012345")).toHaveValue("");
  });

  it("switches straight away when nothing is typed", async () => {
    renderPage();
    nextDay();
    fireEvent.change(screen.getByLabelText("Count date"), {
      target: { value: "2026-10-08" },
    });
    await waitFor(() =>
      expect(useLotteryDay).toHaveBeenLastCalledWith("2026-10-08"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

const PACK = {
  id: 9, game_id: 1, game_number: "2417", game_name: "Lucky 7s",
  pack_number: "0012345", status: "active", bin_number: "3",
  opening_ticket: 0, received_on: "2026-10-01", activated_on: "2026-10-02",
  settled_on: null, ticket_price: 5, tickets_per_pack: 100, counted: false,
};

describe("Lottery packs — settle / return ask first", () => {
  beforeEach(() => {
    useLotteryPacks.mockReturnValue(ok({ packs: [PACK] }));
  });

  it.each([
    ["Settle", () => settleLotteryPack, "Settled on", [9, "2026-10-05"]],
    ["Return to state", () => returnLotteryPack, "Returned on", [9, "2026-10-05", null]],
  ])("%s confirms in a dialog with its day; Cancel sends nothing", async (label, fn, dateLabel, sent) => {
    renderPage();
    await openTab("Packs");
    const row = screen.getByText("0012345").closest("tr")!;
    await userEvent.click(within(row).getByRole("button", { name: label }));
    let dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(fn()).not.toHaveBeenCalled();

    await userEvent.click(within(row).getByRole("button", { name: label }));
    dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(dateLabel), {
      target: { value: "2026-10-05" },
    });
    await userEvent.click(within(dialog).getByRole("button", { name: label }));
    await waitFor(() => expect(fn()).toHaveBeenCalledWith(...(sent as unknown[])));
  });

  it("shows a refusal inside the dialog", async () => {
    settleLotteryPack.mockRejectedValue(new ApiError(409, "Pack has uncounted days.", null));
    renderPage();
    await openTab("Packs");
    const row = screen.getByText("0012345").closest("tr")!;
    await userEvent.click(within(row).getByRole("button", { name: "Settle" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Settle" }));
    expect(await within(dialog).findByText("Pack has uncounted days.")).toBeInTheDocument();
  });
});

describe("Lottery packs — list, row and receive", () => {
  it("lists packs on sale or received first, and filters by status", async () => {
    renderPage();
    await openTab("Packs");
    expect(useLotteryPacks).toHaveBeenLastCalledWith("received,active");
    await userEvent.selectOptions(screen.getByLabelText("Which packs"), "All packs");
    expect(useLotteryPacks).toHaveBeenLastCalledWith(undefined);
    await userEvent.selectOptions(screen.getByLabelText("Which packs"), "Settled");
    expect(useLotteryPacks).toHaveBeenLastCalledWith("settled");
  });

  it("opens the pack from its row and saves its bin and opening ticket", async () => {
    useLotteryPacks.mockReturnValue(ok({ packs: [PACK] }));
    renderPage();
    await openTab("Packs");
    // The action column has no header.
    expect(screen.getAllByRole("columnheader").at(-1)).toHaveTextContent("");
    await userEvent.click(screen.getByRole("button", { name: "Open Pack 0012345" }));
    const dialog = await screen.findByRole("dialog", { name: "Pack 0012345" });
    const bin = within(dialog).getByLabelText("Display bin");
    await userEvent.clear(bin);
    await userEvent.type(bin, "7");
    const opening = within(dialog).getByLabelText(/Opening ticket #/);
    await userEvent.clear(opening);
    await userEvent.type(opening, "12");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateLotteryPack).toHaveBeenCalledWith(9, {
      bin_number: "7", opening_ticket: 12,
    }));
    expect(await screen.findByText("Pack saved.")).toBeInTheDocument();
  });

  it("a counted pack opens read-only", async () => {
    useLotteryPacks.mockReturnValue(ok({ packs: [{ ...PACK, counted: true }] }));
    renderPage();
    await openTab("Packs");
    await userEvent.click(screen.getByRole("button", { name: "Open Pack 0012345" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/already has a day-close count/)).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Display bin")).toBeDisabled();
    expect(within(dialog).queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  });

  it("puts a received pack on sale on the day picked", async () => {
    useLotteryPacks.mockReturnValue(ok({ packs: [{ ...PACK, status: "received", activated_on: null }] }));
    renderPage();
    await openTab("Packs");
    const row = screen.getByText("0012345").closest("tr")!;
    await userEvent.click(within(row).getByRole("button", { name: "Put on sale" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Display bin"), "5");
    fireEvent.change(within(dialog).getByLabelText("On sale from"), {
      target: { value: "2026-10-03" },
    });
    await userEvent.click(within(dialog).getByRole("button", { name: "Put on sale" }));
    await waitFor(() => expect(activateLotteryPack).toHaveBeenCalledWith(9, {
      activated_on: "2026-10-03", opening_ticket: 0, bin_number: "5",
    }));
    expect(await screen.findByText("Pack 0012345 is on sale.")).toBeInTheDocument();
  });

  it("puts a pack settled by mistake back", async () => {
    useLotteryPacks.mockReturnValue(ok({ packs: [{ ...PACK, status: "settled" }] }));
    renderPage();
    await openTab("Packs");
    const row = screen.getByText("0012345").closest("tr")!;
    await userEvent.click(within(row).getByRole("button", { name: "Undo" }));
    const dialog = await screen.findByRole("dialog", { name: "Put pack 0012345 back?" });
    expect(within(dialog).queryByLabelText("Settled on")).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(reopenLotteryPack).toHaveBeenCalledWith(9));
    expect(await screen.findByText("Pack 0012345 is back.")).toBeInTheDocument();
  });

  it("with no games, Receive offers Add game instead of an empty list", async () => {
    renderPage();
    await openTab("Packs");
    await userEvent.click(screen.getByRole("button", { name: "+ Receive pack" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Add a game first")).toBeInTheDocument();
    expect(within(dialog).queryByRole("combobox")).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "+ Add game" }));
    expect(await screen.findByRole("dialog", { name: "Add a game" })).toBeInTheDocument();
  });

  it("receives and puts on sale in one save, then keeps going with the same game", async () => {
    useLotteryGames.mockReturnValue(ok({ games: [GAME] }));
    renderPage();
    await openTab("Packs");
    await userEvent.click(screen.getByRole("button", { name: "+ Receive pack" }));
    const dialog = await screen.findByRole("dialog", { name: "Receive a pack" });
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Game/), "1");
    await userEvent.type(within(dialog).getByLabelText(/^Pack number/), "0001");
    await userEvent.click(within(dialog).getByLabelText("Put it on sale now"));
    await userEvent.type(within(dialog).getByLabelText("Display bin"), "2");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save and add another" }));
    await waitFor(() => expect(receiveLotteryPack).toHaveBeenCalledTimes(1));
    expect(receiveLotteryPack.mock.calls[0][0]).toEqual({
      game_id: 1, pack_number: "0001", received_on: expect.any(String),
      activate: { activated_on: expect.any(String), opening_ticket: 0, bin_number: "2" },
    });
    expect(await screen.findByText("Pack 0001 received and put on sale.")).toBeInTheDocument();
    // Still open, the game kept, the pack number and bin cleared.
    expect(within(dialog).getByLabelText(/^Game/)).toHaveValue("1");
    expect(within(dialog).getByLabelText(/^Pack number/)).toHaveValue("");
    expect(within(dialog).getByLabelText("Display bin")).toHaveValue("");

    await userEvent.type(within(dialog).getByLabelText(/^Pack number/), "0002");
    await userEvent.click(within(dialog).getByLabelText("Put it on sale now"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Receive" }));
    await waitFor(() => expect(receiveLotteryPack).toHaveBeenCalledTimes(2));
    expect(receiveLotteryPack.mock.calls[1][0]).toMatchObject({
      game_id: 1, pack_number: "0002", activate: null,
    });
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Receive a pack" })).not.toBeInTheDocument());
  });
});

describe("Lottery add game", () => {
  it("sends the ticket price as dollars and confirms with a toast", async () => {
    renderPage();
    await openTab("Games");
    await userEvent.click(screen.getByRole("button", { name: "+ Add game" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(/State game #/), "2417");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Lucky 7s");
    await userEvent.type(within(dialog).getByLabelText(/^Ticket price/), "2.50");
    await userEvent.type(within(dialog).getByLabelText(/Tickets per pack/), "100");
    await userEvent.click(within(dialog).getByRole("button", { name: /save|add/i }));
    await waitFor(() => expect(createLotteryGame).toHaveBeenCalledWith({
      game_number: "2417", name: "Lucky 7s",
      ticket_price: 2.5, tickets_per_pack: 100,
    }));
    expect(await screen.findByText("Game #2417 added.")).toBeInTheDocument();
  });
});

describe("Lottery games — rows, edits and lottery.update", () => {
  beforeEach(() => {
    useLotteryGames.mockReturnValue(ok({ games: [GAME] }));
  });

  it("shows Add game but no Delete until the platform gives that box", async () => {
    useLotteryPacks.mockReturnValue(ok({ packs: [PACK] }));
    renderPage();
    await openTab("Games");
    expect(screen.getByRole("button", { name: "+ Add game" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    // Nothing is switched off any more: a game is deleted.
    expect(screen.queryByRole("checkbox", { name: "Show inactive" })).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Status" })).toBeNull();
    await openTab("Packs");
    expect(rowActionNames(screen.getByText("0012345").closest("tr")!)).not.toContain("Delete");
  });

  it("hides them from someone who can only view lottery", async () => {
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: ["lottery.read", "lottery.create"],
    });
    renderPage();
    await openTab("Games");
    expect(screen.queryByRole("button", { name: "+ Add game" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open Game #2417" })).not.toBeInTheDocument();
  });

  it("opens the game from its row and fixes its price while uncounted", async () => {
    renderPage();
    await openTab("Games");
    await userEvent.click(screen.getByRole("button", { name: "Open Game #2417" }));
    const dialog = await screen.findByRole("dialog", { name: "Game #2417" });
    const price = within(dialog).getByLabelText(/^Ticket price/);
    await userEvent.clear(price);
    await userEvent.type(price, "10");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateLotteryGame).toHaveBeenCalledWith(1, {
      name: "Lucky 7s", ticket_price: 10, tickets_per_pack: 100,
    }));
    expect(await screen.findByText("Game saved.")).toBeInTheDocument();
  });

  it("locks price and pack size once a pack is counted", async () => {
    useLotteryGames.mockReturnValue(ok({ games: [{ ...GAME, has_counts: true }] }));
    renderPage();
    await openTab("Games");
    await userEvent.click(screen.getByRole("button", { name: "Open Game #2417" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText(/^Ticket price/)).toBeDisabled();
    expect(within(dialog).getByLabelText(/Tickets per pack/)).toBeDisabled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateLotteryGame).toHaveBeenCalledWith(1, { name: "Lucky 7s" }));
  });

  it("asks before deleting a game, and says why one is refused", async () => {
    signInAs({ also: ["lottery.delete"] });
    const why = "2 packs of this game are still in the store. Settle, return or delete them on the Packs tab first.";
    deleteLotteryGame.mockRejectedValueOnce(new ApiError(409, why, { detail: why }));
    renderPage();
    await openTab("Games");
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Delete game #2417?" }));
    expect(deleteLotteryGame).not.toHaveBeenCalled();
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent(why);
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Game #2417 deleted.")).toBeInTheDocument();
    expect(deleteLotteryGame).toHaveBeenLastCalledWith(1);
  });

  it("deletes a pack after asking, warning about one on sale", async () => {
    signInAs({ also: ["lottery.delete"] });
    useLotteryPacks.mockReturnValue(ok({ packs: [PACK] }));
    renderPage();
    await openTab("Packs");
    await clickRowAction(screen.getByText("0012345").closest("tr")!, "Delete");
    const dialog = within(await screen.findByRole("dialog", { name: "Delete pack 0012345?" }));
    expect(dialog.getByText(/This pack is on sale/)).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteLotteryPack).toHaveBeenCalledWith(PACK.id));
    expect(await screen.findByText("Pack 0012345 deleted.")).toBeInTheDocument();
  });

  it("a day's pack that left takes no new count", () => {
    useLotteryDay.mockReturnValue(ok({
      ...daySummary, rows: [{ ...daySummary.rows[0], open: false }, daySummary.rows[1]],
    }));
    renderPage();
    expect(screen.getByLabelText("Closing count for pack 0012345")).toBeDisabled();
    expect(screen.getByLabelText("Closing count for pack 0099999")).toBeEnabled();
  });

  it("reads in Spanish on every tab", async () => {
    useLotteryPacks.mockReturnValue(ok({ packs: [PACK, { ...PACK, id: 10, pack_number: "0077", status: "lost" }] }));
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: /Lotería/ })).toBeInTheDocument();
    expect(screen.getByText("Boletos vendidos")).toBeInTheDocument();
    expect(screen.getByLabelText("Conteo al cierre del paquete 0099999")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar todos los conteos" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["lot."])).toEqual([]);

    await openTab("Paquetes");
    expect(screen.getByText("0012345").closest("tr")).toHaveTextContent("a la venta");
    // A status the SPA does not list shows as sent.
    expect(screen.getByText("0077").closest("tr")).toHaveTextContent("lost");
    await userEvent.click(within(screen.getByText("0012345").closest("tr")!).getByRole("button", { name: "Liquidar" }));
    expect(await screen.findByRole("dialog", { name: "¿Liquidar el paquete 0012345?" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["lot."])).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    await userEvent.click(screen.getByRole("button", { name: "+ Recibir paquete" }));
    const receive = await screen.findByRole("dialog", { name: "Recibir un paquete" });
    await userEvent.click(within(receive).getByLabelText("Ponerlo a la venta ahora"));
    expect(within(receive).getByRole("button", { name: "Guardar y agregar otro" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["lot."])).toEqual([]);
    await userEvent.click(within(receive).getByRole("button", { name: "Cancelar" }));

    await openTab("Juegos");
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent))
      .toEqual(expect.arrayContaining(["# de juego", "Precio del boleto", "Boletos / paquete"]));
    await userEvent.click(screen.getByRole("button", { name: "+ Agregar juego" }));
    const dialog = await screen.findByRole("dialog", { name: "Agregar un juego" });
    expect(within(dialog).getByLabelText("Boletos por paquete")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["lot."])).toEqual([]);
  });
});
