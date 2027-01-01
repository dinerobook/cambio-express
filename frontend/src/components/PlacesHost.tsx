import { useLayoutEffect, useRef } from "react";
import { useLocation, useNavigationType } from "react-router-dom";

import { opened, visit, type PlaceMove } from "../lib/places";

/** Notes every page the person opens (lib/places.ts). Rendered once
 *  in App, before the routes, so a page's own effects find it noted. */
export function PlacesHost() {
  const { pathname, search, state } = useLocation();
  const type = useNavigationType();
  // What a link said counts when it is followed, not when the browser
  // comes back to it.
  const said = type === "POP"
    ? undefined : (state as { move?: PlaceMove } | null)?.move;
  const first = useRef(true);
  useLayoutEffect(() => {
    if (first.current) opened(pathname, search);
    else visit(pathname, search, said ?? (type === "REPLACE" ? "replace" : "step"));
    first.current = false;
  }, [pathname, search, said, type]);
  return null;
}
