/** Bring what stopped a save into sight: the first box marked wrong,
 *  else the message over the form (`data-save-error`). Called after the
 *  state that draws it is set; a long form's message sits off screen. */
export function showFirstError(within: ParentNode = document): void {
  window.setTimeout(() => {
    const found = within.querySelector<HTMLElement>("[aria-invalid='true']")
      ?? within.querySelector<HTMLElement>("[data-save-error]");
    found?.scrollIntoView?.({ block: "center" });
    found?.focus({ preventScroll: true });
  }, 0);
}
