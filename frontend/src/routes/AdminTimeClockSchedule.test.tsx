import { useState } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AdminTimeClockSchedule from "./AdminTimeClockSchedule";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { todayIso } from "../lib/datetime";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// A week whose shifts failed to load must say so (with Retry), not
// render seven empty "No shifts" columns that invite the admin to
// plan the week a second time.

const useShifts = vi.fn();
const refetch = vi.fn();
const createShift = vi.fn();
const roster = vi.fn();
const readPeople = vi.fn();

vi.mock("../api/timeclock", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/timeclock")>();
  return {
    ...real,
    useShifts: () => useShifts(),
    createShift: (...a: unknown[]) => createShift(...a),
    // The schedule reads the time clock's own roster (2026-12-09).
    useTimeClockRoster: () => {
      const [, draw] = useState(0);
      return {
        data: { employees: roster() }, isLoading: false, isError: false,
        refetch: () => { readPeople(); draw((n) => n + 1); },
      };
    },
  };
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter><AdminTimeClockSchedule /></MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  roster.mockReset().mockReturnValue([{ id: 1, name: "Ana", payroll_enabled: true }]);
  refetch.mockReset();
  readPeople.mockReset();
  createShift.mockReset();
});

describe("AdminTimeClockSchedule", () => {
  it("shows an error with Retry when the week's shifts fail to load", async () => {
    useShifts.mockReturnValue({
      data: undefined, isLoading: false, isError: true, isFetching: false,
      refetch,
    });
    renderPage();
    expect(screen.getByRole("alert"))
      .toHaveTextContent("Couldn't load this week's shifts.");
    expect(screen.queryByText("No shifts")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ Add shift" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("shows the empty week when the load succeeds with no shifts", () => {
    useShifts.mockReturnValue({
      data: { rows: [] }, isLoading: false, isError: false, isFetching: false,
      refetch,
    });
    renderPage();
    expect(screen.getAllByText("No shifts")).toHaveLength(7);
  });

  describe("planning a shift", () => {
    beforeEach(() => {
      useShifts.mockReturnValue({
        data: { rows: [] }, isLoading: false, isError: false, isFetching: false,
        refetch,
      });
    });

    async function openFirstDay(user: ReturnType<typeof userEvent.setup>) {
      await user.click(screen.getAllByRole("button", { name: "+ Add shift" })[0]);
    }

    it("schedules a cashier and closes the form", async () => {
      createShift.mockResolvedValue({ employee_name: "Ana" });
      const user = userEvent.setup();
      renderPage();
      await openFirstDay(user);
      await user.selectOptions(screen.getByLabelText("Cashier"), "1");
      await user.click(screen.getByRole("button", { name: "Add" }));
      expect(createShift).toHaveBeenCalledWith(expect.objectContaining({
        store_employee_id: 1, start_time: "09:00", end_time: "17:00", notes: "",
      }));
      expect(await screen.findByText("Scheduled Ana.")).toBeInTheDocument();
      expect(screen.queryByLabelText("Cashier")).not.toBeInTheDocument();
    });

    it("keeps the form when the save is refused", async () => {
      createShift.mockRejectedValue(new ApiError(409, "Ana already works then.", null));
      const user = userEvent.setup();
      renderPage();
      await openFirstDay(user);
      await user.selectOptions(screen.getByLabelText("Cashier"), "1");
      await user.click(screen.getByRole("button", { name: "Add" }));
      expect(await screen.findByText("Ana already works then.")).toBeInTheDocument();
      expect(screen.getByLabelText("Cashier")).toHaveValue("1");
      expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    });

    it("asks before Cancel drops a filled-in shift; an untouched one closes at once", async () => {
      const user = userEvent.setup();
      renderPage();
      await openFirstDay(user);
      await user.click(screen.getByRole("button", { name: "Cancel" }));
      expect(screen.queryByLabelText("Cashier")).not.toBeInTheDocument();

      await openFirstDay(user);
      await user.selectOptions(screen.getByLabelText("Cashier"), "1");
      await user.click(screen.getByRole("button", { name: "Cancel" }));
      await user.click(await screen.findByRole("button", { name: "Keep editing" }));
      expect(screen.getByLabelText("Cashier")).toHaveValue("1");
      await user.click(screen.getByRole("button", { name: "Cancel" }));
      await user.click(await screen.findByRole("button", { name: "Leave" }));
      expect(screen.queryByLabelText("Cashier")).not.toBeInTheDocument();
    });
  });
});

// Owner, 2026-12-28: no new shift for a person whose payroll is off;
// what was planned before stays.
describe("Who a shift can be for", () => {
  const BOSS = { id: 9, name: "Boss", payroll_enabled: false };
  const names = () => within(screen.getByLabelText("Cashier"))
    .getAllByRole("option").slice(1).map((o) => o.textContent);
  const week = (rows: object[]) => useShifts.mockReturnValue({
    data: { rows }, isLoading: false, isError: false, isFetching: false, refetch,
  });
  const bossShift = () => ({
    id: 5, store_employee_id: 9, employee_name: "Boss", shift_date: todayIso(),
    start_time: "09:00:00", end_time: "17:00:00", notes: "",
  });

  it("offers only people with payroll on for a new shift", async () => {
    roster.mockReturnValue([BOSS, { id: 1, name: "Ana", payroll_enabled: true }]);
    week([]);
    renderPage();
    await userEvent.click(screen.getAllByRole("button", { name: "+ Add shift" })[0]);
    expect(names()).toEqual(["Ana"]);
  });

  it("reads the people again when a shift is refused", async () => {
    const ana = { id: 1, name: "Ana", payroll_enabled: true };
    const eva = { id: 2, name: "Eva", payroll_enabled: true };
    roster.mockReturnValue([ana, eva]);
    week([]);
    createShift.mockRejectedValue(new ApiError(422,
      "Payroll is off for Eva. Switch it on in Edit employee, on the Payroll tab.", null));
    // Switched off on another computer while this form was open.
    readPeople.mockImplementation(() => {
      roster.mockReturnValue([ana, { ...eva, payroll_enabled: false }]);
    });
    renderPage();
    await userEvent.click(screen.getAllByRole("button", { name: "+ Add shift" })[0]);
    await userEvent.selectOptions(screen.getByLabelText("Cashier"), "2");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText(/Payroll is off for Eva/)).toBeInTheDocument();
    expect(names()).toEqual(["Ana"]);
    expect(screen.getByLabelText("Cashier")).toHaveValue("");
  });

  it("keeps the person of a planned shift whose payroll is off by now", async () => {
    roster.mockReturnValue([BOSS, { id: 1, name: "Ana", payroll_enabled: true }]);
    week([bossShift()]);
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(names()).toEqual(["Boss", "Ana"]);
    expect(screen.getByLabelText("Cashier")).toHaveValue("9");
  });

  it("still shows the planned shifts when nobody is on payroll", () => {
    roster.mockReturnValue([BOSS]);
    week([bossShift()]);
    renderPage();
    expect(screen.getByText("Nobody is on payroll yet")).toBeInTheDocument();
    expect(screen.getByText("Boss")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ Add shift" })).toBeNull();
  });

  it("says where to switch payroll on when nobody has it", () => {
    roster.mockReturnValue([BOSS]);
    week([]);
    renderPage();
    expect(screen.getByText("Nobody is on payroll yet")).toBeInTheDocument();
    expect(screen.queryByText("No shifts")).toBeNull();
  });
});

describe("AdminTimeClockSchedule in Spanish", () => {
  it("shows the week, its days and the shift form in Spanish", async () => {
    setLanguage("es");
    useShifts.mockReturnValue({
      data: { rows: [] }, isLoading: false, isError: false, isFetching: false, refetch,
    });
    renderPage();
    expect(screen.getByRole("heading", { name: "Horario" })).toBeInTheDocument();
    expect(screen.getAllByText("Sin turnos")).toHaveLength(7);
    expect(screen.getByText("lun")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["schedule.", "payroll.", "common."])).toEqual([]);
    await userEvent.click(screen.getAllByRole("button", { name: "+ Agregar turno" })[0]);
    expect(screen.getByLabelText("Cajero")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["schedule.", "payroll.", "common."])).toEqual([]);
  });
});
