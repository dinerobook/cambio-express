/** For a layer that goes as it came (a popup, a sheet, the page search):
 *  `ref={leaves}` on its outermost element.
 *
 *  The layer itself is gone the moment it closes, so nothing waits and
 *  its contents never change while they fade. A picture of it stays
 *  behind for the closing movement (`[data-leaves]` in ui.css), out of
 *  reach of the mouse, the keyboard and a screen reader. */
export function leaves(node: HTMLElement | null) {
  if (!node || typeof node.getAnimations !== "function") return;
  return () => {
    const parent = node.parentElement;
    const picture = node.cloneNode(true) as HTMLElement;
    const now = [node, ...node.querySelectorAll<HTMLElement>("*")];
    const then = [picture, ...picture.querySelectorAll<HTMLElement>("*")];
    const scrolled = now.flatMap((el, i) => (
      el.scrollTop || el.scrollLeft ? [[then[i], el.scrollTop, el.scrollLeft] as const] : []
    ));
    now.forEach((el, i) => {
      const copy = then[i];
      // Not to be found twice; a second radio of a name would untick the
      // real one.
      for (const name of ["id", "name", "role", "data-testid", "autofocus"]) copy.removeAttribute(name);
      if (el instanceof HTMLSelectElement) (copy as HTMLSelectElement).selectedIndex = el.selectedIndex;
    });
    picture.inert = true;
    picture.ariaHidden = "true";
    picture.dataset.leaves = "";
    queueMicrotask(() => {
      // Still there: only the ref was let go.
      if (node.isConnected || !parent?.isConnected) return;
      parent.append(picture);
      for (const [el, top, left] of scrolled) el.scrollTo(left, top);
      const moving = picture.getAnimations().map((a) => a.finished);
      void Promise.allSettled(moving).then(() => { picture.remove(); });
    });
  };
}
