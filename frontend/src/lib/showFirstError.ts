/** Bring what stopped a save into sight: the first box marked wrong,
 *  else the message over the form (`data-save-error`). Called after the
 *  state that draws it is set; a long form's message sits off screen.
 *  A refusal of the server is drawn a moment after this is called, so
 *  it is looked for until it is there (a second at most). */
export function showFirstError(within: ParentNode = document, looked = 0): void {
  window.setTimeout(() => {
    const found = within.querySelector<HTMLElement>("[aria-invalid='true']")
      ?? within.querySelector<HTMLElement>("[data-save-error]");
    if (!found) {
      if (looked < 40) showFirstError(within, looked + 1);
      return;
    }
    found.scrollIntoView?.({ block: "center" });
    found.focus({ preventScroll: true });
  }, looked ? 25 : 0);
}
