import { useState } from "react";
import { useSearchParams } from "react-router-dom";

import { canDo } from "./access";

/** An Add popup on a list page (UI-STANDARDS "Popup or page"): open /
 *  close state that also opens itself when the page is reached with
 *  `?add=1`, the address an old `/new` link now redirects to, and
 *  drops that parameter on close. Never opens for someone without
 *  `perm`. */
export function useAddPopup(perm: string): {
  open: boolean;
  show: () => void;
  close: () => void;
} {
  const [params, setParams] = useSearchParams();
  const [open, setOpen] = useState(
    () => params.get("add") === "1" && canDo(perm),
  );
  function close() {
    setOpen(false);
    if (params.has("add")) {
      const next = new URLSearchParams(params);
      next.delete("add");
      setParams(next, { replace: true });
    }
  }
  return { open, show: () => setOpen(true), close };
}
