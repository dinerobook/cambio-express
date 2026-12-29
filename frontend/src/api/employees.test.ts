import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { refreshPeople } from "./employees";

// Payroll switched on for the first person: "+ New entry" went on saying
// "Nobody is on payroll yet" for five minutes, because its list is the
// Time clock's and only the Employees one was read again (2026-12-28).
describe("refreshPeople", () => {
  it("reads every list of the store's people again, and nothing else", () => {
    const qc = new QueryClient();
    const lists = [["employees", 1], ["timeclock", "roster"], ["transfers", "employees", 1]];
    const others = [["timeclock", "status"], ["transfers", "recent", 1, 20]];
    for (const key of [...lists, ...others]) qc.setQueryData(key, {});
    refreshPeople(qc);
    for (const key of lists) expect(qc.getQueryState(key)?.isInvalidated).toBe(true);
    for (const key of others) expect(qc.getQueryState(key)?.isInvalidated).toBe(false);
  });
});
