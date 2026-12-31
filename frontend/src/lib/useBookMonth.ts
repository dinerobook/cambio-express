import { useSearchParams } from "react-router-dom";

import { shiftMonth, storeNow } from "./datetime";

/** The month the store's daily book shows, in the address (`?year=` and
 *  `?month=`): the calendar and the Expenses tab step through the same
 *  one, and a link opens it. A month nobody can show ("2026-12", 13)
 *  opens this one. */
export function useBookMonth() {
  const [sp, setSP] = useSearchParams();
  const now = storeNow();
  const askedYear = Number(sp.get("year"));
  const askedMonth = Number(sp.get("month"));
  const year = askedYear >= 2000 && askedYear < 2100
    ? Math.trunc(askedYear) : now.getFullYear();
  const month = Number.isInteger(askedMonth) && askedMonth >= 1 && askedMonth <= 12
    ? askedMonth : now.getMonth() + 1;

  /** `without`: what else goes from the address in the same step (two
   *  steps in one moment would undo each other). */
  function goTo(y: number, m: number, without: string[] = []) {
    const next = new URLSearchParams(sp);
    for (const key of without) next.delete(key);
    next.set("year", String(y));
    next.set("month", String(m));
    setSP(next, { replace: true });
  }

  function shift(delta: number) {
    const next = shiftMonth(year, month, delta);
    goTo(next.year, next.month);
  }

  return { year, month, goTo, shift };
}

export type BookMonth = ReturnType<typeof useBookMonth>;
