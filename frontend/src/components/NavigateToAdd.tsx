import { Navigate, useSearchParams } from "react-router-dom";

/** An old `/…/new` address whose form is now a popup (UI-STANDARDS
 *  "Popup or page"): send the person to the list with its Add popup
 *  open (`?add=1`, read by `useAddPopup`). With `batchBase`, a
 *  `?batch=<id>` link goes to that batch's page instead, where the
 *  popup opens with the batch preset. */
export function NavigateToAdd({ to, batchBase }: {
  to: string;
  batchBase?: string;
}) {
  const [params] = useSearchParams();
  const batch = Number(params.get("batch"));
  const target = batchBase && batch > 0 ? `${batchBase}/${batch}` : to;
  return <Navigate to={`${target}?add=1`} replace />;
}
