import { useLocation } from "react-router-dom";

/** Catch-all route for route tests: prints where a navigation landed;
 *  what was handed along (`location.state`) is on `data-state`. */
export function Elsewhere() {
  const { pathname, state } = useLocation();
  return (
    <p data-state={state == null ? undefined : JSON.stringify(state)}>
      Navigated to {pathname}
    </p>
  );
}
