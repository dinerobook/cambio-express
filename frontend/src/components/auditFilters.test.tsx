import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useAuditFilters } from "./auditFilters";
import { mockFetch } from "../test/fetchMock";
import { renderRoute } from "../test/renderRoute";

function Targets({ target }: { target: string }) {
  return <p data-testid="t">{useAuditFilters(target)[0].options.map((o) => o.label).join(", ")}</p>;
}

describe("useAuditFilters", () => {
  const MSB = "Transfer, Daily report, ACH batch";
  const RETAIL = "Expense or other income, Expense category";
  it.each([
    ["money services", ["module_money_services"], "", MSB],
    ["retail", ["module_day_close"], "", RETAIL],
    ["both", ["module_day_close", "module_money_services"], "", `${MSB}, ${RETAIL}`],
    // What a link picked stays offered, or it would read as "All".
    ["retail, with a batch picked", ["module_day_close"], "batch", `ACH batch, ${RETAIL}`],
  ])("offers what the business has: %s", async (_, features, target, words) => {
    mockFetch({ "GET /api/v2/auth/session-status": { body: { features } } });
    renderRoute(<Targets target={target} />);
    await waitFor(() => expect(screen.getByTestId("t").textContent).toBe(words));
  });
});
