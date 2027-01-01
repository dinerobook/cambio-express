import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DefaultDepartmentsModal } from "./DefaultDepartmentsModal";
import { ToastProvider } from "./ui";
import type { DefaultDepartment, DefaultDepartments } from "../api/dayclose";
import { ApiError, api } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";

// Setup → Departments → "Import default departments" (owner,
// 2026-12-31). The cases: api/Modules/DayClose/SCENARIOS.md.

vi.mock("../lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/api")>()),
  api: vi.fn(),
}));

const row = (
  key: string, name: string, over: Partial<DefaultDepartment> = {},
): DefaultDepartment => ({
  key, name, type_group: "lottery", side: "in", pos_codes: [], fixed: false,
  register_name: null, existing_name: null, deleted: false, ...over,
});
const FUEL = row("fuel", "Fuel", { type_group: "fuel", pos_codes: ["1024"], fixed: true });
const LOTTERY = row("lottery_sales", "Lottery Sales", {
  pos_codes: ["11"], register_name: "Lottery Ticket",
});
const LOTTO = row("lotto_sales", "Lotto Sales");
const PAID_OUT = row("lottery_paid_out", "Lottery Paid Out", { side: "out" });

/** What the server answers, one list after the other (the last stays);
 *  an Error is a list that does not load. */
let lists: (DefaultDepartments | Error)[] = [];
let save: () => Promise<unknown> = async () => ({ created: 1 });
let sent: unknown[] = [];
let qc: QueryClient;
const onDone = vi.fn();

const list = (departments: DefaultDepartment[], places = true) => ({ departments, places });

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  sent = [];
  lists = [list([FUEL, LOTTERY, PAID_OUT, LOTTO])];
  save = async () => ({ created: 1 });
  onDone.mockReset();
  vi.mocked(api).mockReset().mockImplementation(async (_url, init) => {
    if (init?.method === "POST") {
      sent.push((init as { json: { departments: unknown } }).json.departments);
      return save();
    }
    const next = lists.length > 1 ? lists.shift() : lists[0];
    if (next instanceof Error) throw next;
    return next;
  });
});

async function open() {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <DefaultDepartmentsModal open onClose={vi.fn()} onDone={onDone} />
      </ToastProvider>
    </QueryClientProvider>,
  );
  return screen.findByRole("dialog");
}
const tick = (name: string) => screen.findByRole("checkbox", { name });
const number = (name: string) => screen.getByRole("textbox", { name: `Register number of ${name}` });
const press = (name: RegExp) => userEvent.click(screen.getByRole("button", { name }));

describe("<DefaultDepartmentsModal>", () => {
  it("makes what is ticked, each with the number in its box", async () => {
    const box = await open();
    expect(await tick("Fuel")).toBeChecked();
    expect(number("Fuel")).toHaveValue("1024");
    expect(number("Lottery Sales")).toHaveValue("11");
    expect(number("Lotto Sales")).toHaveValue("");
    expect(box).toHaveTextContent("The same number in every store");
    expect(box).toHaveTextContent("Your register calls it Lottery Ticket");
    expect(box).toHaveTextContent("No number yet");
    // In or Out is said by a word, in its row.
    const out = within(box).getByText("Lottery Paid Out").closest("li") as HTMLElement;
    expect(within(out).getByText("Out")).toBeInTheDocument();
    await userEvent.type(number("Lotto Sales"), "7, 8");
    await press(/^Add 4 departments$/);
    await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1));
    expect(sent).toEqual([[
      { key: "fuel", pos_codes: ["1024"] },
      { key: "lottery_sales", pos_codes: ["11"] },
      { key: "lottery_paid_out", pos_codes: [] },
      { key: "lotto_sales", pos_codes: ["7", "8"] },
    ]]);
  });

  it("an unticked one is not sent", async () => {
    await open();
    await userEvent.click(await tick("Lottery Sales"));
    expect(number("Lottery Sales")).toBeDisabled();
    await press(/^Add 3 departments$/);
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect((sent[0] as { key: string }[]).map((d) => d.key)).toEqual([
      "fuel", "lottery_paid_out", "lotto_sales",
    ]);
  });

  it("starts on the first tick", async () => {
    await open();
    expect(await tick("Fuel")).toHaveFocus();
  });

  it("Enter goes on to the next box and makes nothing", async () => {
    await open();
    await tick("Fuel");
    await userEvent.type(number("Lottery Sales"), "{Enter}");
    expect(number("Lottery Paid Out")).toHaveFocus();
    // A box that is off is passed over; after the last one it stays.
    await userEvent.click(await tick("Lottery Paid Out"));
    await userEvent.type(number("Lottery Sales"), "{Enter}");
    expect(number("Lotto Sales")).toHaveFocus();
    await userEvent.keyboard("7{Enter}");
    expect(number("Lotto Sales")).toHaveFocus();
    // Nor does it on a tick.
    (await tick("Fuel")).focus();
    await userEvent.keyboard("{Enter}");
    expect(number("Fuel")).toHaveFocus();
    expect(sent).toEqual([]);
    expect(onDone).not.toHaveBeenCalled();
  });

  it("nothing ticked, nothing to add", async () => {
    lists = [list([FUEL])];
    await open();
    await userEvent.click(await tick("Fuel"));
    expect(screen.getByRole("button", { name: "Nothing to add" })).toBeDisabled();
    await userEvent.type(screen.getByRole("dialog"), "{Enter}");
    expect(sent).toEqual([]);
  });

  it("says nothing of In and Out where the Daily book takes none", async () => {
    lists = [list([PAID_OUT], false)];
    const box = await open();
    await tick("Lottery Paid Out");
    expect(within(box).queryByText("Out")).toBeNull();
    expect(within(box).queryByText("Daily Book")).toBeNull();
  });

  it("a list that changed is read again", async () => {
    lists = [
      list([FUEL, LOTTO]),
      list([{ ...FUEL, existing_name: "Gas", pos_codes: [] }, LOTTO]),
    ];
    save = async () => { throw new ApiError(409, "You have 'Gas' already.", null); };
    await open();
    await tick("Fuel");
    await userEvent.type(number("Lotto Sales"), "7");
    const page = ["dayclose", "departments", "list"];
    qc.setQueryData(page, { departments: [] });
    await press(/^Add 2 departments$/);
    expect(await screen.findByText("You have it already: Gas")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("You have 'Gas' already.");
    expect(await tick("Fuel")).toBeDisabled();
    // The page behind the popup too, also when nothing more is added.
    expect(qc.getQueryState(page)?.isInvalidated).toBe(true);
    // What was typed is still there, and the rest can be made.
    expect(number("Lotto Sales")).toHaveValue("7");
    save = async () => ({ created: 1 });
    await press(/^Add 1 department$/);
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(sent[1]).toEqual([{ key: "lotto_sales", pos_codes: ["7"] }]);
  });

  it("a refusal stays in the popup", async () => {
    save = async () => { throw new ApiError(500, "Something went wrong.", null); };
    await open();
    await tick("Fuel");
    await press(/^Add 4 departments$/);
    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong.");
    expect(onDone).not.toHaveBeenCalled();
    expect(number("Fuel")).toHaveValue("1024");
  });

  it("a list that does not load can be asked again", async () => {
    lists = [new ApiError(500, "", null), list([FUEL])];
    await open();
    expect(await screen.findByText("Could not load the default departments.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await tick("Fuel")).toBeChecked();
  });

  it("a number in use is said under its box", async () => {
    save = async () => {
      throw new ApiError(409, "POS dept no 11 already belongs to 'Beer'.", null);
    };
    await open();
    await tick("Fuel");
    await press(/^Add 4 departments$/);
    await waitFor(() => expect(number("Lottery Sales")).toHaveAccessibleDescription(
      "POS dept no 11 already belongs to 'Beer'.",
    ));
    expect(number("Fuel")).not.toHaveAccessibleDescription();
    // Another number, and it is gone.
    await userEvent.type(number("Lottery Sales"), "2");
    expect(number("Lottery Sales")).not.toHaveAccessibleDescription();
  });

  it("one number in two boxes is said before saving", async () => {
    await open();
    await tick("Fuel");
    await userEvent.type(number("Lotto Sales"), "7 11");
    await press(/^Add 4 departments$/);
    expect(number("Lotto Sales")).toHaveAccessibleDescription(
      "11 is in the box of Lottery Sales already.",
    );
    expect(sent).toEqual([]);
    // The other one is not wanted after all: its number is free.
    await userEvent.click(await tick("Lottery Sales"));
    await press(/^Add 3 departments$/);
    await waitFor(() => expect(sent).toHaveLength(1));
  });

  it("a number that is none is said", async () => {
    await open();
    await tick("Fuel");
    await userEvent.type(number("Lotto Sales"), "7-A");
    await press(/^Add 4 departments$/);
    expect(number("Lotto Sales")).toHaveAccessibleDescription(/"7-A" is not a register number/);
    expect(sent).toEqual([]);
  });

  it("the other wrong number stays marked", async () => {
    await open();
    await tick("Fuel");
    await userEvent.type(number("Lotto Sales"), "7-A");
    await userEvent.type(number("Lottery Paid Out"), "8-B");
    await press(/^Add 4 departments$/);
    await userEvent.type(number("Lotto Sales"), "{Backspace}{Backspace}");
    expect(number("Lotto Sales")).not.toHaveAccessibleDescription();
    expect(number("Lottery Paid Out")).toHaveAccessibleDescription(/"8-B" is not a register number/);
  });

  it("one that is there has no tick", async () => {
    lists = [list([
      FUEL,
      { ...LOTTO, existing_name: "Lotto Sales" },
      { ...LOTTERY, existing_name: "Scratch Off", pos_codes: [], register_name: null },
    ])];
    await open();
    for (const name of ["Lotto Sales", "Lottery Sales"]) {
      const box = await tick(name);
      expect(box).not.toBeChecked();
      expect(box).toBeDisabled();
      expect(screen.queryByRole("textbox", { name: `Register number of ${name}` })).toBeNull();
    }
    // Nor In or Out: the store may have put it on the other side.
    expect(screen.getAllByText("In")).toHaveLength(1);
    expect(screen.getByText("You have it already")).toBeInTheDocument();
    // Said with the tick, for who hears the page.
    expect(await tick("Lottery Sales")).toHaveAccessibleDescription("You have it already: Scratch Off");
    expect(screen.getByRole("button", { name: "Add 1 department" })).toBeEnabled();
  });

  it("a deleted one starts without a tick", async () => {
    lists = [list([FUEL, { ...LOTTO, deleted: true }])];
    await open();
    const box = await tick("Lotto Sales");
    expect(box).not.toBeChecked();
    expect(screen.getByText("You deleted this one. Tick it to bring it back.")).toBeInTheDocument();
    await userEvent.click(box);
    expect(box).toHaveAccessibleDescription("No number yet");
    await press(/^Add 2 departments$/);
    await waitFor(() => expect(sent).toHaveLength(1));
  });

  it("all there, nothing to add", async () => {
    lists = [list([{ ...FUEL, existing_name: "Fuel" }, { ...LOTTO, existing_name: "Lotto" }])];
    await open();
    expect(await screen.findByText("You have all the default departments already.")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("speaks Spanish", async () => {
    setLanguage("es");
    try {
      const box = await open();
      expect(await screen.findByText("El mismo número en todas las tiendas")).toBeInTheDocument();
      expect(box).toHaveTextContent("Importar departamentos predeterminados");
      expect(screen.getByRole("button", { name: "Agregar 4 departamentos" })).toBeEnabled();
    } finally {
      setLanguage("en");
    }
  });
});
