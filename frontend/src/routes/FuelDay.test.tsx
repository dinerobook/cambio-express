import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import FuelDay from "./FuelDay";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
import { englishLeftovers } from "../test/i18n";
import { signInAs } from "../test/renderRoute";

// The fuel book for one day: one row per grade.
//   - what the pumps sold comes from the register; a typed number is
//     kept over it, with the register's figure and "Use" beside it;
//   - the book inventory and the over / short come from the server;
//   - a row is saved when the cursor leaves it, and a box nobody
//     touched never stores the register's figure as typed;
//   - a blend shows its mix and has no tank boxes;
//   - a grade the register sold that is not set up is pointed out.

const fetchDay = vi.fn();
const updateFuelDay = vi.fn();

vi.mock("../api/fuel", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/fuel")>()),
  useFuelDay: (day: string) => useQuery({
    queryKey: ["fuel", "day", 1, day],
    queryFn: () => fetchDay(day),
    retry: false,
  }),
  updateFuelDay: (...a: unknown[]) => updateFuelDay(...a),
}));

const DAY = "2026-11-25";

const GRADES = [
  { id: 1, code: "001", name: "Regular", kind: "tank", blend: [], in_use: true, has_figures: true },
  {
    id: 2, code: "002", name: "Plus", kind: "blend", in_use: true, has_figures: true,
    blend: [
      { source_grade_id: 1, source_name: "Regular", percent: 66 },
      { source_grade_id: 3, source_name: "Super", percent: 34 },
    ],
  },
  { id: 3, code: "003", name: "Super", kind: "tank", blend: [], in_use: true, has_figures: true },
];

function line(over: Record<string, unknown>) {
  return {
    register_gallons: null, register_amount_cents: null,
    gallons_sold: null, amount_sold_cents: null,
    sold_gallons: 0, sold_amount_cents: 0, delivered_gallons: null,
    invoice_gallons: null, invoice_cost_per_gallon_cents: null,
    blend_out_gallons: 0, opening_inches: null, opening_gallons: null,
    opening_from: null, opening_estimated: false, books_gallons: null,
    closing_inches: null, closing_gallons: null, over_short_gallons: null,
    large_over_short: false, sold_missing_day: null, sold_no_tank: null, delivery_again_day: null,
    ...over,
  };
}

function day(over: Record<string, unknown> = {}) {
  return {
    day: DAY,
    grades: GRADES,
    lines: [
      line({
        grade_id: 1, register_gallons: 512.375, register_amount_cents: 152_995,
        sold_gallons: 512.375, sold_amount_cents: 152_995,
        blend_out_gallons: 16.934, opening_gallons: 2400, opening_inches: 30.25,
        opening_from: "2026-11-24", books_gallons: 1870.691,
        closing_inches: 25.25, closing_gallons: 1870, over_short_gallons: -0.691,
      }),
      line({
        grade_id: 2, register_gallons: 25.657, register_amount_cents: 8_465,
        sold_gallons: 25.657, sold_amount_cents: 8_465,
      }),
      line({
        grade_id: 3, register_gallons: 34.126, register_amount_cents: 12_968,
        sold_gallons: 34.126, sold_amount_cents: 12_968,
        blend_out_gallons: 8.723, opening_gallons: 1750, opening_inches: 53.25,
        opening_from: "2026-11-24", books_gallons: 1707.151,
      }),
    ],
    unset: [],
    has_register_data: true,
    totals: { gallons: 572.158, amount_cents: 174_428 },
    notes: "",
    updated_at: null,
    large_over_short_gallons: 50,
    ...over,
  };
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const page = render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[`/fuel?date=${DAY}`]}>
          <FuelDay />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { ...page, qc };
}

async function gradeRow(name: string) {
  return within(await screen.findByRole("group", { name }));
}

beforeEach(() => {
  fetchDay.mockReset().mockResolvedValue(day());
  updateFuelDay.mockReset().mockImplementation(async () => day());
});
afterEach(() => setLanguage("en"));

describe("FuelDay: the day's invoices fill Delivered", () => {
  it("shows the invoice's gallons in the box and its cost per gallon under it", async () => {
    fetchDay.mockResolvedValue(day({
      lines: [line({ grade_id: 1, invoice_gallons: 7450, invoice_cost_per_gallon_cents: 285 })],
    }));
    renderPage();
    expect(await screen.findByText("Invoice 7,450 gal · $2.85 / gal")).toBeInTheDocument();
    const box = screen.getAllByLabelText(/Delivered/)[0] as HTMLInputElement;
    expect(box.value).toBe("7450");
  });
});

describe("FuelDay", () => {
  it("shows each grade's opening, sales, book inventory and over / short", async () => {
    renderPage();
    const regular = await gradeRow("Regular");
    expect(regular.getByText("2,400")).toBeInTheDocument();
    expect(regular.getByText("30.25 in")).toBeInTheDocument();
    expect(regular.getByLabelText("Gallons sold, Regular")).toHaveValue(512.375);
    expect(regular.getByLabelText("Amount sold, Regular")).toHaveValue(1529.95);
    expect(regular.getByText("1,870.691")).toBeInTheDocument();
    expect(regular.getByText("Blends took 16.934 gal")).toBeInTheDocument();
    expect(regular.getByText("-0.691")).toBeInTheDocument();
    // The box still holds the register's figure: marked as matching.
    expect(regular.getAllByText("Register 512.375 gal")[0]).toBeInTheDocument();
    expect(regular.queryByRole("button", { name: /^Use/ })).not.toBeInTheDocument();
    // Totals of every grade.
    expect(screen.getByText("572.158 gal")).toBeInTheDocument();
    expect(screen.getByText("$1,744.28")).toBeInTheDocument();
  });

  it("shows a blend's mix and no tank boxes", async () => {
    renderPage();
    const plus = await gradeRow("Plus");
    expect(plus.getByText("66% Regular · 34% Super")).toBeInTheDocument();
    expect(plus.getByLabelText("Gallons sold, Plus")).toHaveValue(25.657);
    expect(plus.queryByLabelText("Closing stick gallons, Plus")).not.toBeInTheDocument();
    expect(plus.queryByLabelText("Delivered, Plus")).not.toBeInTheDocument();
  });

  it("saves a row when the cursor leaves it, never storing the register's figure as typed", async () => {
    renderPage();
    const sup = await gradeRow("Super");
    await userEvent.type(sup.getByLabelText("Closing stick inches, Super"), "52.25");
    await userEvent.type(sup.getByLabelText("Closing stick gallons, Super"), "1705");
    await userEvent.type(sup.getByLabelText("Delivered, Super"), "500");
    expect(updateFuelDay).not.toHaveBeenCalled();
    await userEvent.click(screen.getByLabelText("Notes"));
    await waitFor(() => expect(updateFuelDay).toHaveBeenCalledTimes(1));
    expect(updateFuelDay).toHaveBeenCalledWith(DAY, {
      lines: [{
        grade_id: 3, delivered_gallons: 500, closing_inches: 52.25, closing_gallons: 1705,
      }],
    });
    expect(await screen.findByText(/^Saved/)).toBeInTheDocument();
  });

  it("keeps a typed sale over the register's, and Use takes the register's back", async () => {
    fetchDay.mockResolvedValue(day({
      lines: [
        line({
          grade_id: 1, register_gallons: 512.375, register_amount_cents: 152_995,
          gallons_sold: 500, sold_gallons: 500, sold_amount_cents: 152_995,
        }),
      ],
    }));
    renderPage();
    const regular = await gradeRow("Regular");
    expect(regular.getByLabelText("Gallons sold, Regular")).toHaveValue(500);
    await userEvent.click(regular.getByRole("button", { name: "Use: Register 512.375 gal" }));
    await waitFor(() => expect(updateFuelDay).toHaveBeenCalledWith(DAY, {
      lines: [{ grade_id: 1, gallons_sold: null }],
    }));
  });

  it("Use saves the row's typed boxes with it", async () => {
    fetchDay.mockResolvedValue(day({
      lines: [line({
        grade_id: 1, register_gallons: 512.375, gallons_sold: 500, sold_gallons: 500,
      })],
    }));
    renderPage();
    const regular = await gradeRow("Regular");
    await userEvent.type(regular.getByLabelText("Closing stick gallons, Regular"), "1700");
    await userEvent.click(regular.getByRole("button", { name: "Use: Register 512.375 gal" }));
    await waitFor(() => expect(updateFuelDay).toHaveBeenCalledWith(DAY, {
      lines: [{ grade_id: 1, gallons_sold: null, closing_gallons: 1700 }],
    }));
  });

  it("Retry sends a Use that did not arrive again, not the figure it replaced", async () => {
    fetchDay.mockResolvedValue(day({
      lines: [line({
        grade_id: 1, register_gallons: 512.375, gallons_sold: 500, sold_gallons: 500,
      })],
    }));
    updateFuelDay.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    renderPage();
    const regular = await gradeRow("Regular");
    await userEvent.click(regular.getByRole("button", { name: "Use: Register 512.375 gal" }));
    await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
    await waitFor(() => expect(updateFuelDay).toHaveBeenCalledTimes(2));
    expect(updateFuelDay).toHaveBeenLastCalledWith(DAY, {
      lines: [{ grade_id: 1, gallons_sold: null }],
    });
  });

  it("keeps a row that failed on the page until that row is saved", async () => {
    updateFuelDay.mockRejectedValueOnce(new ApiError(400, "Regular: the closing stick is too big.", null));
    renderPage();
    const regular = await gradeRow("Regular");
    const box = regular.getByLabelText("Closing stick gallons, Regular");
    await userEvent.clear(box);
    await userEvent.type(box, "99999");
    await userEvent.click(screen.getByLabelText("Notes"));
    expect(await screen.findByText("Regular: the closing stick is too big.")).toBeInTheDocument();
    // Another row saves: the refused one is still said.
    const sup = await gradeRow("Super");
    await userEvent.type(sup.getByLabelText("Delivered, Super"), "500");
    await userEvent.click(screen.getByLabelText("Notes"));
    await waitFor(() => expect(updateFuelDay).toHaveBeenCalledTimes(2));
    expect(screen.getByText("Regular: the closing stick is too big.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(updateFuelDay).toHaveBeenLastCalledWith(DAY, {
      lines: [{ grade_id: 1, closing_gallons: 99999 }],
    }));
    await waitFor(() => expect(
      screen.queryByText("Regular: the closing stick is too big."),
    ).not.toBeInTheDocument());
  });

  it("says why the over / short waits, and when a truck may be counted twice", async () => {
    fetchDay.mockResolvedValue(day({
      lines: [line({
        grade_id: 1, sold_missing_day: "2026-11-24", delivery_again_day: "2026-11-23",
      })],
    }));
    renderPage();
    const regular = await gradeRow("Regular");
    expect(regular.getByText(/^No gallons sold for/)).toBeInTheDocument();
    expect(regular.getByText(/^Also counted on/)).toBeInTheDocument();
  });

  it("says when the opening is carried forward, and flags a big over / short", async () => {
    fetchDay.mockResolvedValue(day({
      lines: [
        line({
          grade_id: 1, opening_gallons: 2771.998, opening_estimated: true,
          opening_from: "2026-11-23", books_gallons: 2259.623,
          closing_gallons: 2400, over_short_gallons: 140.377, large_over_short: true,
        }),
      ],
    }));
    renderPage();
    const regular = await gradeRow("Regular");
    expect(regular.getByText(/^Estimated: last stick/)).toBeInTheDocument();
    expect(regular.getByText("+140.377")).toBeInTheDocument();
    expect(regular.getByText("Check the stick")).toBeInTheDocument();
  });

  it("says before the first stick reading that there is no book yet", async () => {
    fetchDay.mockResolvedValue(day({ lines: [line({ grade_id: 1 })] }));
    renderPage();
    const regular = await gradeRow("Regular");
    expect(regular.getByText("First day: type today's closing stick — tomorrow opens from it")).toBeInTheDocument();
  });

  it("points out a grade the register sold that is not set up", async () => {
    fetchDay.mockResolvedValue(day({
      unset: [{ code: "004", gallons: 55.5, amount_cents: 20_000 }],
    }));
    renderPage();
    expect(await screen.findByText(
      "Sold at the register but not set up as a grade, so not counted here: grade 004 (55.5 gal, $200.00).",
    )).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Set up grades" })[0])
      .toHaveAttribute("href", "/fuel/grades");
  });

  it("says when the register's report has not arrived", async () => {
    fetchDay.mockResolvedValue(day({ has_register_data: false }));
    renderPage();
    expect(await screen.findByText(/has not arrived/)).toBeInTheDocument();
  });

  it("shows 0 under the sold boxes when the register sent nothing", async () => {
    fetchDay.mockResolvedValue(day({
      has_register_data: false,
      lines: [line({ grade_id: 1, gallons_sold: 500, amount_sold_cents: 150_000,
        sold_gallons: 500, sold_amount_cents: 150_000 })],
    }));
    renderPage();
    const regular = await gradeRow("Regular");
    // A typed figure against nothing from the register: marked as
    // different, and no Use (nothing to take back).
    expect(regular.getAllByText("Register 0 gal")[0]).toBeInTheDocument();
    expect(regular.getAllByText("Register $0.00")[0]).toBeInTheDocument();
    expect(regular.getAllByRole("img", { name: "Different from the register." }))
      .not.toHaveLength(0);
    expect(regular.queryByRole("button", { name: /^Use/ })).not.toBeInTheDocument();
  });

  // Ready-made grades have ids below zero until the store's first save
  // (api/Modules/Fuel/Services/ready_grades.py).
  function asReady(sheet: ReturnType<typeof day>) {
    return {
      ...sheet,
      grades: sheet.grades.map((g) => ({
        ...g, id: -g.id,
        blend: g.blend.map((p) => ({ ...p, source_grade_id: -p.source_grade_id })),
      })),
      lines: sheet.lines.map((l) => ({ ...l, grade_id: -(l as unknown as { grade_id: number }).grade_id })),
    };
  }

  it("keeps what is being typed when the first save makes the grades the store's own", async () => {
    fetchDay.mockResolvedValue(asReady(day()));
    let land: (sheet: unknown) => void = () => {};
    updateFuelDay.mockImplementationOnce(() => new Promise((ok) => { land = ok; }));
    const { qc } = renderPage();
    // What the Grades and Invoices tabs read before this save.
    const listed = ["fuel", "grades", 1];
    qc.setQueryData(listed, { grades: [], register_codes: [] });
    await userEvent.type(
      (await gradeRow("Regular")).getByLabelText("Delivered, Regular"), "500",
    );
    const box = (await gradeRow("Super")).getByLabelText("Closing stick gallons, Super");
    await userEvent.type(box, "17");
    expect(updateFuelDay).toHaveBeenCalledWith(DAY, {
      lines: [{ grade_id: -1, delivered_gallons: 500 }],
    });
    // The answer has the same grades with ids of their own.
    await act(async () => { land(day()); });
    expect(await screen.findByText(/^Saved/)).toBeInTheDocument();
    expect(qc.getQueryState(listed)?.isInvalidated).toBe(true);
    expect(box).toBeInTheDocument();
    expect(box).toHaveValue(17);
    expect(box).toHaveFocus();
    await userEvent.type(box, "05");
    await userEvent.click(screen.getByLabelText("Notes"));
    await waitFor(() => expect(updateFuelDay).toHaveBeenCalledTimes(2));
    expect(updateFuelDay).toHaveBeenLastCalledWith(DAY, {
      lines: [{ grade_id: 3, closing_gallons: 1705 }],
    });
  });

  it("retries a refused row after another one's save changed the ids", async () => {
    fetchDay.mockResolvedValue(asReady(day()));
    updateFuelDay.mockRejectedValueOnce(new ApiError(500, "Try again.", null));
    renderPage();
    await userEvent.type(
      (await gradeRow("Regular")).getByLabelText("Delivered, Regular"), "500",
    );
    await userEvent.type(
      (await gradeRow("Super")).getByLabelText("Delivered, Super"), "700",
    );
    await userEvent.click(screen.getByLabelText("Notes"));
    await waitFor(() => expect(updateFuelDay).toHaveBeenCalledTimes(2));
    expect((await gradeRow("Regular")).getByLabelText("Delivered, Regular")).toHaveValue(500);
    await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
    await waitFor(() => expect(updateFuelDay).toHaveBeenLastCalledWith(DAY, {
      lines: [{ grade_id: 1, delivered_gallons: 500 }],
    }));
    await waitFor(() => expect(screen.queryByText("Try again.")).not.toBeInTheDocument());
  });

  it("reads the grades and the days afresh at the next opening after a refusal", async () => {
    updateFuelDay.mockRejectedValue(
      new ApiError(404, "The fuel grades changed. Open the page again.", null),
    );
    const { qc } = renderPage();
    qc.setQueryData(["fuel", "grades", 1], { grades: [], register_codes: [] });
    await userEvent.type(
      (await gradeRow("Regular")).getByLabelText("Delivered, Regular"), "500",
    );
    await userEvent.click(screen.getByLabelText("Notes"));
    await screen.findByText("The fuel grades changed. Open the page again.");
    expect(qc.getQueryState(["fuel", "grades", 1])?.isInvalidated).toBe(true);
    expect(qc.getQueryState(["fuel", "day", 1, DAY])?.isInvalidated).toBe(true);
    // Not behind the page: what was typed stays in its box.
    expect(fetchDay).toHaveBeenCalledTimes(1);
    expect((await gradeRow("Regular")).getByLabelText("Delivered, Regular")).toHaveValue(500);
  });

  /** Regular's delivery is typed and refused; then Super's save brings
   *  the grades as somebody changed them meanwhile. */
  async function refusedThen(sheet: ReturnType<typeof day>) {
    updateFuelDay
      .mockRejectedValueOnce(new ApiError(500, "Try again.", null))
      .mockResolvedValueOnce(sheet);
    renderPage();
    await userEvent.type(
      (await gradeRow("Regular")).getByLabelText("Delivered, Regular"), "500",
    );
    await userEvent.type(
      (await gradeRow("Super")).getByLabelText("Delivered, Super"), "700",
    );
    await userEvent.click(screen.getByLabelText("Notes"));
    await waitFor(() => expect(updateFuelDay).toHaveBeenCalledTimes(2));
  }

  it("keeps a typed figure on its grade when the numbers change", async () => {
    // Regular is 010 now, and Diesel has its old number.
    await refusedThen(day({
      grades: [
        { ...GRADES[0], id: 4, name: "Diesel" }, GRADES[1], GRADES[2],
        { ...GRADES[0], code: "010" },
      ],
      lines: [line({ grade_id: 4 }), ...day().lines],
    }));
    expect((await gradeRow("Diesel")).getByLabelText("Delivered, Diesel")).toHaveValue(null);
    expect((await gradeRow("Regular")).getByLabelText("Delivered, Regular")).toHaveValue(500);
    await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
    await waitFor(() => expect(updateFuelDay).toHaveBeenLastCalledWith(DAY, {
      lines: [{ grade_id: 1, delivered_gallons: 500 }],
    }));
  });

  it("never puts a ready-made grade's figure on another that took its number", async () => {
    // Somebody moved Super to 004 and added Diesel as 003, before this
    // page's first save.
    fetchDay.mockResolvedValue(asReady(day()));
    updateFuelDay
      .mockRejectedValueOnce(new ApiError(500, "Try again.", null))
      .mockResolvedValueOnce(day({
        grades: [
          GRADES[0], GRADES[1], { ...GRADES[2], id: 4, name: "Diesel" },
          { ...GRADES[2], code: "004" },
        ],
        lines: [...day().lines, line({ grade_id: 4 })],
      }));
    renderPage();
    await userEvent.type(
      (await gradeRow("Super")).getByLabelText("Delivered, Super"), "700",
    );
    await userEvent.type(screen.getByLabelText("Notes"), "x");
    await userEvent.tab();
    expect((await gradeRow("Diesel")).getByLabelText("Delivered, Diesel")).toHaveValue(null);
    await userEvent.click(screen.getByRole("button", { name: "Previous day" }));
    expect(await screen.findByRole("button", { name: "Leave" })).toBeInTheDocument();
  });

  it("says so when the grade being typed on is changed by somebody else", async () => {
    // Super became Premium before this page's first save.
    fetchDay.mockResolvedValue(asReady(day()));
    let land: (sheet: unknown) => void = () => {};
    updateFuelDay.mockImplementationOnce(() => new Promise((ok) => { land = ok; }));
    renderPage();
    await userEvent.type(
      (await gradeRow("Regular")).getByLabelText("Delivered, Regular"), "500",
    );
    await userEvent.type(
      (await gradeRow("Super")).getByLabelText("Closing stick gallons, Super"), "1705",
    );
    await act(async () => {
      land(day({ grades: [GRADES[0], GRADES[1], { ...GRADES[2], name: "Premium" }] }));
    });
    expect(await screen.findByText("The fuel grades changed. Open the page again."))
      .toBeInTheDocument();
    expect(screen.queryByText(/^Saved/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Previous day" }));
    expect(await screen.findByRole("button", { name: "Leave" })).toBeInTheDocument();
    expect(fetchDay).not.toHaveBeenCalledWith("2026-11-24");
  });

  it("keeps the notes being typed while a row's save lands, and says nothing of them", async () => {
    let land: (sheet: unknown) => void = () => {};
    updateFuelDay.mockImplementationOnce(() => new Promise((ok) => { land = ok; }));
    renderPage();
    await userEvent.type(
      (await gradeRow("Regular")).getByLabelText("Delivered, Regular"), "500",
    );
    await userEvent.type(screen.getByLabelText("Notes"), "Pump 3");
    await act(async () => { land(day({ updated_at: "2026-11-25T18:00:00" })); });
    expect(await screen.findByText(/^Saved/)).toBeInTheDocument();
    expect(screen.getByLabelText("Notes")).toHaveValue("Pump 3");
    expect(screen.queryByText("The fuel grades changed. Open the page again.")).toBeNull();
  });

  it("asks before leaving when a refused row's grade is gone", async () => {
    await refusedThen(day({ grades: GRADES.slice(1), lines: day().lines.slice(1) }));
    await waitFor(() => expect(screen.queryByRole("group", { name: "Regular" }))
      .not.toBeInTheDocument());
    expect(screen.queryByText(/^Saved/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Previous day" }));
    expect(await screen.findByRole("button", { name: "Leave" })).toBeInTheDocument();
    expect(fetchDay).not.toHaveBeenCalledWith("2026-11-24");
  });

  it("sends a store with no grades to set them up", async () => {
    fetchDay.mockResolvedValue(day({ grades: [], lines: [] }));
    renderPage();
    expect(await screen.findByText("No fuel grades yet")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Set up grades" })[0])
      .toHaveAttribute("href", "/fuel/grades");
  });

  it("tells a store without the fuel book so, not an error", async () => {
    fetchDay.mockRejectedValue(
      new ApiError(404, "The fuel book is not switched on for this store.", {}),
    );
    renderPage();
    expect(await screen.findByText("The fuel book is not switched on")).toBeInTheDocument();
  });

  it("is read only for someone who may only view the book", async () => {
    // The Daily book's Edit types nothing here: Fuel has its own.
    signInAs({ role: "employee", permissions: ["day_close.read", "day_close.update", "fuel.read"] });
    renderPage();
    const regular = await gradeRow("Regular");
    expect(regular.getByLabelText("Closing stick gallons, Regular")).toBeDisabled();
    expect(regular.getByLabelText("Gallons sold, Regular")).toBeDisabled();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    renderPage();
    await screen.findByRole("group", { name: "Regular" });
    expect(screen.getAllByText("Inventario en libros").length).toBeGreaterThan(0);
    expect(englishLeftovers(document.body, ["fuel."])).toEqual([]);
  });

  it("asks before a day with an unsaved row is left, and never says Saved beside it", async () => {
    updateFuelDay.mockRejectedValue(new ApiError(400, "Regular: the closing stick is too big.", null));
    renderPage();
    const regular = await gradeRow("Regular");
    await userEvent.clear(regular.getByLabelText("Closing stick gallons, Regular"));
    await userEvent.type(regular.getByLabelText("Closing stick gallons, Regular"), "99999");
    await userEvent.click(screen.getByLabelText("Notes"));
    await screen.findByText("Regular: the closing stick is too big.");
    // The notes save: the row still is not.
    updateFuelDay.mockResolvedValueOnce(day());
    await userEvent.type(screen.getByLabelText("Notes"), "x");
    await userEvent.tab();
    await waitFor(() => expect(updateFuelDay).toHaveBeenCalledTimes(2));
    expect(screen.queryByText(/^Saved/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Previous day" }));
    await userEvent.click(await screen.findByRole("button", { name: "Leave" }));
    await waitFor(() => expect(fetchDay).toHaveBeenLastCalledWith("2026-11-24"));
  });
});
