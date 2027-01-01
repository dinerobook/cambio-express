import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

import type { IsoRange } from "./dateRanges";
import { isIsoDay, monthStartIso, todayIso } from "./datetime";

/** A report's From / To period. */
export interface ReportPeriod {
  from: string;
  to: string;
  setRange: (next: IsoRange) => void;
}

/** The period every report drilldown shows (store and platform
 *  alike): `from` / `to` read from the URL, this month to today when
 *  absent, and written back to it (replace, not push) so a report's
 *  link opens on the same period. */
export function useReportPeriod(): ReportPeriod {
  const [params, setParams] = useSearchParams();
  const [{ from, to }, setRange] = useState<IsoRange>(() => {
    const day = (key: string, fallback: string) => {
      const asked = params.get(key) ?? "";
      return isIsoDay(asked) ? asked : fallback;
    };
    return { from: day("from", monthStartIso()), to: day("to", todayIso()) };
  });

  useEffect(() => {
    const next = new URLSearchParams(params);
    next.set("from", from);
    next.set("to", to);
    setParams(next, { replace: true });
  }, [from, to]);  // eslint-disable-line react-hooks/exhaustive-deps

  return { from, to, setRange };
}
