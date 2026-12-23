import { fireEvent, screen, within } from "@testing-library/react";

/** What the (i) inside `root` says: opens it the way a tap does.
 *  `name` when the box holds more than one. */
export function tipText(root: HTMLElement, name: string | RegExp = "More info"): string {
  fireEvent.click(within(root).getByRole("button", { name }));
  return screen.getByRole("tooltip").textContent ?? "";
}
