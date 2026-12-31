import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuditFilterFields } from "./AuditFilterFields";
import { setLanguage } from "../i18n";
import { mockFetch } from "../test/fetchMock";
import { renderRoute } from "../test/renderRoute";

// The one Target / Action pair over every audit feed (store Audit log,
// a person's Activity, the superadmin store page).

afterEach(() => setLanguage("en"));

describe("<AuditFilterFields>", () => {
  it("reports each pick to the page", async () => {
    const onTarget = vi.fn();
    const onAction = vi.fn();
    renderRoute(<AuditFilterFields target="" action="" onTarget={onTarget} onAction={onAction} />);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Target" }), "transfer");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Action" }), "delete");
    expect(onTarget).toHaveBeenCalledWith("transfer");
    expect(onAction).toHaveBeenCalledWith("delete");
  });

  it("takes a fuller accessible name when the page has several lists", () => {
    renderRoute(
      <AuditFilterFields
        target="batch" action="lock" onTarget={() => {}} onAction={() => {}}
        targetAria="Activity target" actionAria="Activity action"
      />,
    );
    expect(screen.getByRole("combobox", { name: "Activity target" })).toHaveValue("batch");
    expect(screen.getByRole("combobox", { name: "Activity action" })).toHaveValue("lock");
  });

  it("offers what each business has, and keeps what is picked", async () => {
    const offered = () => within(screen.getByRole("combobox", { name: "Target" }))
      .getAllByRole("option").map((o) => o.textContent);
    const show = (features: string[], target = "") => {
      mockFetch({ "GET /api/v2/auth/session-status": { body: { features } } });
      return renderRoute(
        <AuditFilterFields target={target} action="" onTarget={() => {}} onAction={() => {}} />,
      );
    };
    const MSB = ["All", "Transfer", "Daily report", "ACH batch"];
    const RETAIL = ["Expense or other income", "Expense category"];
    const msb = show(["module_money_services"]);
    await waitFor(() => expect(offered()).toEqual(MSB));
    msb.unmount();
    const shop = show(["module_day_close"]);
    await waitFor(() => expect(offered()).toEqual(["All", ...RETAIL]));
    shop.unmount();
    const both = show(["module_day_close", "module_money_services"]);
    await waitFor(() => expect(offered()).toEqual([...MSB, ...RETAIL]));
    both.unmount();
    show(["module_day_close"], "batch");
    await waitFor(() => expect(offered()).toEqual(["All", "ACH batch", ...RETAIL]));
  });

  it("says Target the same way in Spanish everywhere", () => {
    setLanguage("es");
    renderRoute(<AuditFilterFields target="" action="" onTarget={() => {}} onAction={() => {}} />);
    expect(screen.getByText("Objeto")).toBeInTheDocument();
    expect(screen.getByText("Acción")).toBeInTheDocument();
  });
});
