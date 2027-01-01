import { useState } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AdminTimeClock from "./AdminTimeClock";
import { ToastProvider } from "../components/ui/Toast";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { setDisplayTimezone } from "../lib/datetime";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { openFilters } from "../test/filters";

// Payroll history shows and edits punches on the STORE's clock. The
// server stores naive UTC: a 10:00 clock-in in Chicago is
// "2026-10-09T15:00:00". Before, the list read that as local time and
// the edit form saved it back shifted by the UTC offset, so every
// "Save changes" moved the punch by 5 hours.

const adminCreateEntry = vi.fn();
const adminUpdateEntry = vi.fn();
const history = vi.fn();
const roster = vi.fn();
const readPeople = vi.fn();

const ROW = {
  id: 41, store_employee_id: 3, employee_name: "Ana",
  clock_in_at: "2026-10-09T15:00:00", clock_out_at: "2026-10-09T23:30:00",
  hours_worked: 8.5, notes: "", status: "pending", adjusted: false,
  break_started_at: null, break_minutes: 0, late_minutes: null,
};
const LIST = {
  data: {
    rows: [ROW], total_hours: 8.5, approved_hours: 0, pending_hours: 8.5,
    late_threshold_minutes: 5,
  },
  isLoading: false, isError: false, refetch: vi.fn(),
};

vi.mock("../api/timeclock", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/timeclock")>()),
  useAdminTimeClock: () => LIST,
  useTimeClockHistory: (id: number) => history(id),
  adminCreateEntry: (...a: unknown[]) => adminCreateEntry(...a),
  adminUpdateEntry: (...a: unknown[]) => adminUpdateEntry(...a),
  adminDeleteEntry: vi.fn(),
  useTimeClockRoster: () => {
    const [, draw] = useState(0);
    return { ...roster(), refetch: () => { readPeople(); draw((n) => n + 1); } };
  },
}));
vi.mock("../api/account", () => ({
  useStoreInfo: () => ({ data: { store: { timeclock_late_minutes_threshold: 5 } } }),
  updateStoreInfo: vi.fn(),
}));

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter><AdminTimeClock /></MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

function input(dialog: HTMLElement, label: RegExp): HTMLInputElement {
  return within(dialog).getByLabelText(label) as HTMLInputElement;
}

beforeEach(() => {
  setDisplayTimezone("America/Chicago");
  adminCreateEntry.mockReset().mockResolvedValue({});
  adminUpdateEntry.mockReset().mockResolvedValue({});
  readPeople.mockReset();
  history.mockReset().mockReturnValue({ data: undefined, isLoading: true });
  roster.mockReset().mockReturnValue({ data: { employees: [
    { id: 3, name: "Ana", payroll_enabled: true },
  ] } });
});

describe("Who a new entry can be for", () => {
  // Owner, 2026-12-28: "agar payroll disable ha toh mat dikhana".
  // The first option is "pick a roster member".
  const names = (box: HTMLElement) => within(box).getAllByRole("option")
    .slice(1).map((o) => o.textContent);

  it("offers only people with payroll on for a new entry", async () => {
    roster.mockReturnValue({ data: { employees: [
      { id: 9, name: "Boss", payroll_enabled: false },
      { id: 3, name: "Ana", payroll_enabled: true },
      { id: 4, name: "Luis", payroll_enabled: true },
    ] } });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "+ New entry" }));
    const dialog = await screen.findByRole("dialog");
    expect(names(within(dialog).getByLabelText(/^Roster name/))).toEqual(["Ana", "Luis"]);
    expect(within(dialog).getByLabelText(/^Roster name/)).toHaveValue("3");
  });

  it("says where to switch payroll on when nobody has it", async () => {
    roster.mockReturnValue({ data: { employees: [
      { id: 9, name: "Boss", payroll_enabled: false },
    ] } });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "+ New entry" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Nobody is on payroll yet")).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Open Employees" }))
      .toHaveAttribute("href", "/employees");
    expect(within(dialog).queryByLabelText(/^Roster name/)).toBeNull();
  });

  it("does not say nobody is on payroll while the list is missing", async () => {
    roster.mockReturnValue({ data: undefined, isError: true });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "+ New entry" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByText("Nobody is on payroll yet")).toBeNull();
    expect(within(dialog).getByRole("alert")).toBeInTheDocument();
  });

  it("reads the people again when an entry is refused", async () => {
    const ana = { id: 3, name: "Ana", payroll_enabled: true };
    const luis = { id: 4, name: "Luis", payroll_enabled: true };
    roster.mockReturnValue({ data: { employees: [ana, luis] } });
    // Switched off on another computer while this form was open.
    readPeople.mockImplementation(() => {
      roster.mockReturnValue({ data: { employees: [{ ...ana, payroll_enabled: false }, luis] } });
    });
    adminCreateEntry.mockRejectedValue(new ApiError(422,
      "Payroll is off for Ana. Switch it on in Edit employee, on the Payroll tab.", null));
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "+ New entry" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(input(dialog, /^Clock in/), "2026-12-01T09:00");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create entry" }));
    expect(await within(dialog).findByText(/Payroll is off for Ana/)).toBeInTheDocument();
    await waitFor(() => expect(names(within(dialog).getByLabelText(/^Roster name/)))
      .toEqual(["Luis"]));
    expect(within(dialog).getByLabelText(/^Roster name/)).toHaveValue("");
  });

  it("says since when they are clocked in when the entry has no clock out", async () => {
    const ana = { id: 3, name: "Ana", payroll_enabled: true };
    roster.mockReturnValue({ data: { employees: [ana] } });
    readPeople.mockImplementation(() => {});
    adminCreateEntry.mockRejectedValueOnce(new ApiError(409,
      "Ana is already clocked in, since 2026-12-01T03:00:00. Fill in Clock out for this shift, "
      + "or finish the other one first.", null)).mockResolvedValue({});
    LIST.refetch.mockClear();
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "+ New entry" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(input(dialog, /^Clock in/), "2026-12-01T09:00");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create entry" }));
    expect(await within(dialog).findByText(
      "Ana is already clocked in, since Nov 30, 2026, 21:00 CST. Fill in Clock out for this shift, "
      + "or finish the other one first.")).toBeInTheDocument();
    // The page behind shows the other shift, and what was typed is kept.
    expect(LIST.refetch).toHaveBeenCalledTimes(1);
    expect(input(dialog, /^Clock in/)).toHaveValue("2026-12-01T09:00");
    await userEvent.type(input(dialog, /^Clock out/), "2026-12-01T17:00");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create entry" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("the filter by person still lists somebody whose payroll is off", async () => {
    roster.mockReturnValue({ data: { employees: [
      { id: 9, name: "Boss", payroll_enabled: false },
      { id: 3, name: "Ana", payroll_enabled: true },
    ] } });
    renderPage();
    await openFilters();
    expect(screen.getByRole("option", { name: "Boss" })).toBeInTheDocument();
  });

  it("keeps an old entry's person when their payroll is off by now", async () => {
    roster.mockReturnValue({ data: { employees: [
      { id: 3, name: "Ana", payroll_enabled: false },
      { id: 4, name: "Luis", payroll_enabled: true },
    ] } });
    renderPage();
    await userEvent.click(screen.getAllByRole("button", { name: /^Open / })[0]);
    const dialog = await screen.findByRole("dialog");
    expect(names(within(dialog).getByLabelText(/^Roster name/))).toEqual(["Ana"]);
  });
});

// A shift opens to its change history from the caret on the left of
// its row, the app's one open/close pattern (owner, 2026-12-13); a
// click on the row itself still opens the edit popup.
describe("Shift history under its row", () => {
  it("opens the history from the caret, not from the row menu", async () => {
    history.mockReturnValue({
      data: { rows: [] }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderPage();
    const caret = screen.getByRole("button", { name: /^Show the history of Ana/ });
    expect(caret).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "Logs" })).not.toBeInTheDocument();
    await userEvent.click(caret);
    expect(caret).toHaveAttribute("aria-expanded", "true");
    expect(history).toHaveBeenCalledWith(41);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(caret);
    expect(caret).toHaveAttribute("aria-expanded", "false");
  });

  it("says when the history cannot be loaded, with a retry", async () => {
    const refetch = vi.fn();
    history.mockReturnValue({ data: undefined, isLoading: false, isError: true, refetch });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: /^Show the history of Ana/ }));
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });
});

describe("Payroll history on the store clock", () => {
  it("lists punches in the store's timezone", () => {
    renderPage();
    expect(screen.getByText("Oct 9, 2026, 10:00 CDT")).toBeInTheDocument();
    expect(screen.getByText("Oct 9, 2026, 18:30 CDT")).toBeInTheDocument();
  });

  it("prefills the edit form on the store clock and saves only the time changed", async () => {
    renderPage();
    await userEvent.click(screen.getAllByRole("button", { name: /^Open / })[0]);
    const dialog = await screen.findByRole("dialog");
    expect(input(dialog, /^Clock in/).value).toBe("2026-10-09T10:00");
    expect(input(dialog, /^Clock out/).value).toBe("2026-10-09T18:30");
    fireEvent.change(input(dialog, /^Clock out/), { target: { value: "2026-10-09T19:00" } });
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(adminUpdateEntry).toHaveBeenCalledWith(41, {
      clock_out_at: "2026-10-10T00:00:00.000Z", notes: "", status: "pending",
    }));
  });

  it("opens a shift again only when its clock out is emptied here", async () => {
    // The list still shows Ana at work; she has clocked out since.
    LIST.data.rows = [{ ...ROW, clock_out_at: null as unknown as string }];
    try {
      renderPage();
      await userEvent.click(screen.getAllByRole("button", { name: /^Open / })[0]);
      const dialog = await screen.findByRole("dialog");
      await userEvent.type(within(dialog).getByLabelText(/^Notes/), "late bus");
      await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
      await waitFor(() => expect(adminUpdateEntry).toHaveBeenCalledWith(41, {
        notes: "late bus", status: "pending",
      }));
    } finally { LIST.data.rows = [ROW]; }
  });

  it("empties the clock out and moves the clock in when a person does", async () => {
    renderPage();
    await userEvent.click(screen.getAllByRole("button", { name: /^Open / })[0]);
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(input(dialog, /^Clock in/), { target: { value: "2026-10-09T09:45" } });
    fireEvent.change(input(dialog, /^Clock out/), { target: { value: "" } });
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(adminUpdateEntry).toHaveBeenCalledWith(41, {
      clock_in_at: "2026-10-09T14:45:00.000Z", clock_out_at: null,
      notes: "", status: "pending",
    }));
  });

  it("reads a back-filled punch as store time", async () => {
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: /New entry/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(input(dialog, /^Clock in/), "2026-10-08T09:15");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create entry" }));
    await waitFor(() => expect(adminCreateEntry).toHaveBeenCalledWith(expect.objectContaining({
      store_employee_id: 3,
      clock_in_at: "2026-10-08T14:15:00.000Z",
      clock_out_at: null,
    })));
  });

  it("keeps the form open with the server's message when a save fails", async () => {
    adminUpdateEntry.mockRejectedValue(
      new ApiError(422, "Clock out must be after clock in.", {}),
    );
    renderPage();
    await userEvent.click(screen.getAllByRole("button", { name: /^Open / })[0]);
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await within(dialog).findByText("Clock out must be after clock in."))
      .toBeInTheDocument();
  });

  it("shows nothing to someone without the Payroll & shifts box", () => {
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: TEST_ADMIN.permissions.filter((p) => p !== "payroll.update"),
    });
    renderPage();
    expect(screen.getByText("This needs the Payroll & shifts permission.")).toBeInTheDocument();
    expect(screen.queryByText("Oct 9, 2026, 10:00 CDT")).not.toBeInTheDocument();
  });
});

// Spanish (UI-STANDARDS §10): headings, pills, row actions and the
// entry popup read in Spanish; the status is still sent in English.
describe("Payroll history in Spanish", () => {
  const P = ["payroll.", "timeclock.", "common."];

  it("shows the list and the edit popup in Spanish, saving English values", async () => {
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: "Nómina" })).toBeInTheDocument();
    expect(screen.getByText("Pendiente")).toBeInTheDocument();
    expect(screen.getByText("Horas aprobadas")).toBeInTheDocument();
    expect(englishLeftovers(document.body, P)).toEqual([]);

    await userEvent.click(screen.getAllByRole("button", { name: /^Abrir / })[0]);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Editar registro" })).toBeInTheDocument();
    expect(within(dialog).getByRole("option", { name: "Aprobado" })).toHaveValue("approved");
    expect(englishLeftovers(dialog, P)).toEqual([]);
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Estado/), "approved");
    await userEvent.click(within(dialog).getByRole("button", { name: "Guardar cambios" }));
    await waitFor(() => expect(adminUpdateEntry).toHaveBeenCalledWith(
      41, expect.objectContaining({ status: "approved" }),
    ));
  });
});
