import { lazy } from "react";

/** A page whose file is still on its way (a slow connection): the app
 *  keeps the old one on the screen until it is there. */
export const StillLoading = lazy(() => new Promise<never>(() => {}));
