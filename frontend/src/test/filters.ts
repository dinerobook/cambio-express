import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect } from "vitest";

const BUTTON = /^(Filters|Filtros)/;

/** Opens a list's Filters panel (kit <FilterBar>) and returns it. */
export async function openFilters(): Promise<HTMLElement> {
  await userEvent.click(screen.getByRole("button", { name: BUTTON }));
  return screen.findByRole("dialog", { name: BUTTON });
}

/** Picks one choice of one filter, then closes the panel. */
export async function pickFilter(label: string, choice: string) {
  const panel = await openFilters();
  await userEvent.selectOptions(within(panel).getByLabelText(label), choice);
  await userEvent.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog", { name: BUTTON })).toBeNull());
}
