import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import FuelGrades from "./FuelGrades";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
import { englishLeftovers } from "../test/i18n";
import { signInAs } from "../test/renderRoute";

// The grades a store sells: each with the register's grade number, a
// tank or a blend, and a blend's mix (shares of the grades with a
// tank, adding up to 100%).

const fetchGrades = vi.fn();
const addFuelGrade = vi.fn();
const updateFuelGrade = vi.fn();
const deleteFuelGrade = vi.fn();

vi.mock("../api/fuel", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/fuel")>()),
  useFuelGrades: () => useQuery({
    queryKey: ["fuel", "grades", 1],
    queryFn: () => fetchGrades(),
    retry: false,
  }),
  addFuelGrade: (...a: unknown[]) => addFuelGrade(...a),
  updateFuelGrade: (...a: unknown[]) => updateFuelGrade(...a),
  deleteFuelGrade: (...a: unknown[]) => deleteFuelGrade(...a),
}));

const REGULAR = { id: 1, code: "001", name: "Regular", kind: "tank", blend: [], in_use: true, has_figures: false };
const SUPER = { id: 3, code: "003", name: "Super", kind: "tank", blend: [], in_use: true, has_figures: false };
const PLUS = {
  id: 2, code: "002", name: "Plus", kind: "blend", in_use: false, has_figures: false,
  blend: [
    { source_grade_id: 1, source_name: "Regular", percent: 66 },
    { source_grade_id: 3, source_name: "Super", percent: 34 },
  ],
};
const DIESEL = { id: 4, code: "004", name: "Diesel", kind: "tank", blend: [], in_use: false, has_figures: false };

function grades(over: Record<string, unknown> = {}) {
  return {
    grades: [REGULAR, PLUS, SUPER, DIESEL],
    register_codes: [{ code: "005", last_day: "2026-11-25" }],
    ...over,
  };
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const page = render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/fuel/grades"]}>
          <FuelGrades />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { ...page, qc };
}

async function item(name: string) {
  const cell = await screen.findByText(name, { selector: "strong" });
  return within(cell.closest("tr") as HTMLElement);
}

// "Add grade" opens a popup from the page header.
async function openAdd() {
  await userEvent.click(await screen.findByRole("button", { name: "+ Add grade" }));
  return within(await screen.findByRole("dialog"));
}

beforeEach(() => {
  fetchGrades.mockReset().mockResolvedValue(grades());
  addFuelGrade.mockReset();
  updateFuelGrade.mockReset();
  deleteFuelGrade.mockReset();
});
afterEach(() => setLanguage("en"));

describe("FuelGrades", () => {
  it("lists each grade with its register number, tank or blend, and a blend's mix", async () => {
    signInAs({ also: ["fuel_setup.delete"] });
    renderPage();
    const plus = await item("Plus");
    expect(plus.getByText("Register grade 002")).toBeInTheDocument();
    expect(plus.getByText("Blend")).toBeInTheDocument();
    expect(plus.getByText("66% Regular · 34% Super")).toBeInTheDocument();
    const regular = await item("Regular");
    expect(regular.getByText("Tank")).toBeInTheDocument();
    // In a mix or holding figures: no Delete.
    expect(regular.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    expect((await item("Diesel")).getByRole("button", { name: "Delete" })).toBeInTheDocument();
  });

  it("says why a grade has no Delete, to who could delete", async () => {
    fetchGrades.mockResolvedValue(grades({
      grades: [
        REGULAR, PLUS, { ...SUPER, has_figures: true },
        { ...DIESEL, in_use: true, has_figures: true },
      ],
    }));
    signInAs({ also: ["fuel_setup.delete"] });
    const { unmount } = renderPage();
    expect((await item("Regular")).getByText("Can't be deleted: it is in the mix of Plus."))
      .toBeInTheDocument();
    // Its figures stay whatever is done with Plus: said first.
    for (const name of ["Super", "Diesel"]) {
      expect((await item(name)).getByText(
        "Can't be deleted: the register sold it, or a figure is typed on it.",
      )).toBeInTheDocument();
    }
    expect((await item("Plus")).queryByText(/^Can't be deleted/)).not.toBeInTheDocument();
    unmount();
    // Nobody without the box is told about a button they never see.
    signInAs({});
    renderPage();
    await item("Regular");
    expect(screen.queryByText(/^Can't be deleted/)).not.toBeInTheDocument();
  });

  it("keeps a mix being typed when the grades are read again behind the popup", async () => {
    // Ready-made grades (ids below zero), until somebody else's first
    // save gives them ids of their own.
    const ready = (g: typeof PLUS) => ({
      ...g, id: -g.id, blend: g.blend.map((p) => ({ ...p, source_grade_id: -p.source_grade_id })),
    });
    fetchGrades.mockResolvedValueOnce(grades({
      grades: [ready(REGULAR as typeof PLUS), ready(PLUS), ready(SUPER as typeof PLUS)],
    }));
    updateFuelGrade.mockResolvedValue(grades());
    const { qc } = renderPage();
    await item("Plus");
    await userEvent.click(screen.getByRole("button", { name: "Open Plus" }));
    const dialog = within(await screen.findByRole("dialog"));
    const regular = dialog.getByLabelText("Share of Regular");
    await userEvent.clear(regular);
    await userEvent.type(regular, "60");
    await act(async () => { await qc.refetchQueries({ queryKey: ["fuel", "grades"] }); });
    expect(await screen.findByText("Diesel", { selector: "strong" })).toBeInTheDocument();
    expect(dialog.getByLabelText("Share of Regular")).toHaveValue(60);
    await userEvent.clear(dialog.getByLabelText("Share of Super"));
    await userEvent.type(dialog.getByLabelText("Share of Super"), "40");
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    // The server knows the ready-made grades' ids after that too.
    await waitFor(() => expect(updateFuelGrade).toHaveBeenCalledWith(-2, {
      name: "Plus", kind: "blend",
      blend: [
        { source_grade_id: -1, percent: 60 }, { source_grade_id: -3, percent: 40 },
      ],
    }));
  });

  it("adds a grade, offering the numbers the register sold", async () => {
    addFuelGrade.mockResolvedValue(grades());
    renderPage();
    const dialog = await openAdd();
    const add = dialog.getByRole("button", { name: "Add grade" });
    expect(add).toBeDisabled();
    await userEvent.click(dialog.getByRole("button", { name: "005" }));
    expect(dialog.getByLabelText(/^Register grade number/)).toHaveValue("005");
    await userEvent.type(dialog.getByLabelText(/^Name/), " Kerosene ");
    await userEvent.click(dialog.getByRole("button", { name: "Blend" }));
    await userEvent.click(add);
    // No share typed: the blend is added and its mix set later.
    await waitFor(() => expect(addFuelGrade).toHaveBeenCalledWith(
      "005", "Kerosene", "blend", undefined,
    ));
    expect(await screen.findByText("Kerosene added.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows a blend's mix in the Add popup as soon as Blend is chosen", async () => {
    // Owner, 2026-12-17: choosing Blend showed nothing under it.
    addFuelGrade.mockResolvedValue(grades());
    renderPage();
    const dialog = await openAdd();
    await userEvent.type(dialog.getByLabelText(/^Register grade number/), "006");
    await userEvent.type(dialog.getByLabelText(/^Name/), "Midgrade");
    // A tank has no mix.
    expect(dialog.queryByLabelText("Share of Regular")).not.toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Blend" }));
    // Only the grades with a tank are offered, never a blend.
    expect(dialog.getByLabelText("Share of Regular")).toBeInTheDocument();
    expect(dialog.getByLabelText("Share of Diesel")).toBeInTheDocument();
    expect(dialog.queryByLabelText("Share of Plus")).not.toBeInTheDocument();

    const add = dialog.getByRole("button", { name: "Add grade" });
    await userEvent.type(dialog.getByLabelText("Share of Regular"), "66");
    await userEvent.type(dialog.getByLabelText("Share of Super"), "33");
    expect(dialog.getByText("Total 99%. The shares add up to 100%.")).toBeInTheDocument();
    expect(add).toBeDisabled();
    await userEvent.clear(dialog.getByLabelText("Share of Super"));
    await userEvent.type(dialog.getByLabelText("Share of Super"), "34");
    expect(add).toBeEnabled();
    await userEvent.click(add);
    await waitFor(() => expect(addFuelGrade).toHaveBeenCalledWith(
      "006", "Midgrade", "blend",
      [{ source_grade_id: 1, percent: 66 }, { source_grade_id: 3, percent: 34 }],
    ));
  });

  it("says why a grade could not be added", async () => {
    addFuelGrade.mockRejectedValue(new ApiError(422, "Grade number 001 is already set up.", {}));
    renderPage();
    const dialog = await openAdd();
    await userEvent.type(dialog.getByLabelText(/^Register grade number/), "001");
    await userEvent.type(dialog.getByLabelText(/^Name/), "Unleaded");
    await userEvent.click(dialog.getByRole("button", { name: "Add grade" }));
    expect(await dialog.findByText("Grade number 001 is already set up.")).toBeInTheDocument();
  });

  it("sets a blend's mix: shares of the grades with a tank, adding up to 100%", async () => {
    updateFuelGrade.mockResolvedValue(grades());
    renderPage();
    await item("Plus");
    await userEvent.click(screen.getByRole("button", { name: "Open Plus" }));
    const dialog = within(await screen.findByRole("dialog"));
    const regular = dialog.getByLabelText("Share of Regular");
    expect(regular).toHaveValue(66);
    // Only grades with a tank are offered; not the blend itself.
    expect(dialog.queryByLabelText("Share of Plus")).not.toBeInTheDocument();
    await userEvent.clear(regular);
    await userEvent.type(regular, "60");
    expect(dialog.getByText("Total 94%. The shares add up to 100%.")).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.clear(dialog.getByLabelText("Share of Super"));
    await userEvent.type(dialog.getByLabelText("Share of Super"), "40");
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateFuelGrade).toHaveBeenCalledWith(2, {
      name: "Plus", kind: "blend",
      blend: [
        { source_grade_id: 1, percent: 60 },
        { source_grade_id: 3, percent: 40 },
        { source_grade_id: 4, percent: 0 },
      ].filter((p) => p.percent > 0),
    }));
    expect(await screen.findByText("Grade saved.")).toBeInTheDocument();
  });

  it("corrects a grade number typed wrong, in the grade's own popup", async () => {
    updateFuelGrade.mockResolvedValue(grades());
    renderPage();
    await item("Diesel");
    await userEvent.click(screen.getByRole("button", { name: "Open Diesel" }));
    const dialog = within(await screen.findByRole("dialog"));
    const code = dialog.getByLabelText(/^Register grade number/);
    expect(code).toHaveValue("004");
    await userEvent.clear(code);
    await userEvent.type(code, "040");
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateFuelGrade).toHaveBeenCalledWith(4, {
      name: "Diesel", code: "040", kind: "tank",
    }));
  });

  it("names a number the register sold that no grade has, and offers it on Edit", async () => {
    // The register sends "1" for what the ready-made list calls 001.
    fetchGrades.mockResolvedValue(grades({
      grades: [{ ...REGULAR, id: -1 }],
      register_codes: [{ code: "1", last_day: "2026-11-27" }],
    }));
    updateFuelGrade.mockResolvedValue(grades({ register_codes: [] }));
    renderPage();
    expect(await screen.findByText(/^The register sold a grade number that is not set up here: 1\. /))
      .toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open Regular" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "1" }));
    // The days the register sold "1" are Regular's from then on.
    expect(dialog.getByText("This also changes the days already in the fuel book."))
      .toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateFuelGrade).toHaveBeenCalledWith(-1, {
      name: "Regular", code: "1", kind: "tank",
    }));
    await waitFor(() => expect(screen.queryByText(/^The register sold a grade/))
      .not.toBeInTheDocument());
  });

  it("warns that the past days change, for a grade with figures", async () => {
    fetchGrades.mockResolvedValue(grades({
      grades: [{ ...REGULAR, has_figures: true }, PLUS, SUPER],
    }));
    renderPage();
    await item("Regular");
    await userEvent.click(screen.getByRole("button", { name: "Open Regular" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.type(dialog.getByLabelText(/^Register grade number/), "0");
    expect(dialog.getByText("This also changes the days already in the fuel book."))
      .toBeInTheDocument();
  });

  it("says nothing of past days for a number the register never sold", async () => {
    renderPage();
    await item("Regular");
    await userEvent.click(screen.getByRole("button", { name: "Open Regular" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.type(dialog.getByLabelText(/^Register grade number/), "0");
    expect(dialog.queryByText(/also changes the days/)).not.toBeInTheDocument();
  });

  it("reads the grades afresh at the next opening after a refusal", async () => {
    signInAs({ also: ["fuel_setup.delete"] });
    const refusal = new ApiError(404, "The fuel grades changed. Open the page again.", {});
    addFuelGrade.mockRejectedValue(refusal);
    updateFuelGrade.mockRejectedValue(refusal);
    deleteFuelGrade.mockRejectedValue(refusal);
    async function submit(press: string) {
      await userEvent.click(within(await screen.findByRole("dialog"))
        .getByRole("button", { name: press }));
    }
    for (const act of [
      async () => {
        const dialog = await openAdd();
        await userEvent.type(dialog.getByLabelText(/^Register grade number/), "009");
        await userEvent.type(dialog.getByLabelText(/^Name/), "Kerosene");
        await submit("Add grade");
      },
      async () => {
        await item("Diesel");
        await userEvent.click(screen.getByRole("button", { name: "Open Diesel" }));
        await submit("Save");
      },
      async () => {
        await userEvent.click((await item("Diesel")).getByRole("button", { name: "Delete" }));
        await submit("Delete");
      },
    ]) {
      const { qc, unmount } = renderPage();
      await act();
      expect(await screen.findByText(refusal.message)).toBeInTheDocument();
      expect(qc.getQueryState(["fuel", "grades", 1])?.isInvalidated).toBe(true);
      unmount();
    }
    // Not behind an open popup.
    expect(fetchGrades).toHaveBeenCalledTimes(3);
  });

  it("deletes a grade that holds nothing, after asking", async () => {
    signInAs({ also: ["fuel_setup.delete"] });
    deleteFuelGrade.mockResolvedValue(grades({ grades: [REGULAR, PLUS, SUPER] }));
    renderPage();
    await userEvent.click((await item("Diesel")).getByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/Delete Diesel\?/)).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteFuelGrade).toHaveBeenCalledWith(4));
    expect(await screen.findByText("Diesel deleted.")).toBeInTheDocument();
  });

  it("shows the grades without the setup to someone who may only view", async () => {
    signInAs({ role: "employee", permissions: ["fuel.read"] });
    renderPage();
    await item("Regular");
    expect(screen.queryByRole("button", { name: "+ Add grade" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Open / })).not.toBeInTheDocument();
  });

  it("tells a store without the fuel book so", async () => {
    fetchGrades.mockRejectedValue(new ApiError(404, "off", {}));
    renderPage();
    expect(await screen.findByText("The fuel book is not switched on")).toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    // Without Diesel: a name in the list, and an English word of ours.
    fetchGrades.mockResolvedValue(grades({ grades: [REGULAR, PLUS, SUPER] }));
    signInAs({ also: ["fuel_setup.delete"] });
    renderPage();
    await item("Regular");
    expect(screen.getAllByText("Tanque").length).toBeGreaterThan(0);
    expect(englishLeftovers(document.body, ["fuel."])).toEqual([]);
  });
});
