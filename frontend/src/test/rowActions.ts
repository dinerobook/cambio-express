import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

/** Click a row's action by name, wherever `<RowActions>` put it: an
 *  inline button, or an item under the row's "⋯" menu (a row with
 *  three or more actions keeps one button and moves the rest there).
 *  `scope` is the row (or any element holding its actions). */
export async function clickRowAction(
  scope: HTMLElement, name: string | RegExp,
): Promise<void> {
  const inline = within(scope).queryByRole("button", { name });
  if (inline) {
    await userEvent.click(inline);
    return;
  }
  await openRowMenu(scope);
  await userEvent.click(await screen.findByRole("menuitem", { name }));
}

/** Open the row's "⋯" menu and return the menu, to look at its items. */
export async function openRowMenu(scope: HTMLElement): Promise<HTMLElement> {
  await userEvent.click(
    within(scope).getByRole("button", { name: /^(More actions|Más acciones)$/ }),
  );
  return screen.findByRole("menu");
}

/** Every action the row offers, inline or under "⋯", by name. */
export async function rowActionNames(scope: HTMLElement): Promise<string[]> {
  const inline = within(scope).queryAllByRole("button")
    .map((b) => b.getAttribute("aria-label") || b.textContent || "")
    .filter((n) => !/^(More actions|Más acciones)$/.test(n));
  const more = within(scope).queryByRole("button", { name: /^(More actions|Más acciones)$/ });
  if (!more) return inline;
  const menu = await openRowMenu(scope);
  const items = within(menu).getAllByRole("menuitem").map((i) => i.textContent || "");
  await userEvent.keyboard("{Escape}");
  return [...inline, ...items];
}
