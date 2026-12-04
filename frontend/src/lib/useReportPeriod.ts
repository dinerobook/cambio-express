import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { monthStartIso, todayIso } from "./datetime";

/** A report's From / To period. */
export interface ReportPeriod {
  from: string;
  to: string;
  setFrom: (next: string) => void;
  setTo: (next: string) => void;
}

/** The period every report drilldown shows (store, owner and platform
 *  alike): `from` / `to` read from the URL, this month to today when
 *  absent, and written back to it (replace, not push) so a report's
 *  link opens on the same period. */
export function useReportPeriod(): ReportPeriod {
  const [params, setParams] = useSearchParams();
  const [from, setFrom] = useState(() => params.get("from") || monthStartIso());
  const [to, setTo] = useState(() => params.get("to") || todayIso());

  useEffect(() => {
    const next = new URLSearchParams(params);
    next.set("from", from);
    next.set("to", to);
    setParams(next, { replace: true });
  }, [from, to]);  // eslint-disable-line react-hooks/exhaustive-deps

  return { from, to, setFrom, setTo };
}
