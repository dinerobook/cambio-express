import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { InfoList, InfoRow } from "./InfoList";

// Read-only facts as label / value rows (owner, 2026-12-09, after the
// PaceUI study): a description list, so each label is announced with
// its value, and never a disabled text box.

describe("<InfoList>", () => {
  it("pairs each label with its value in a description list", () => {
    render(
      <InfoList>
        <InfoRow label="Role" value="Admin" />
        <InfoRow label="Total" value="$1,017.50" emphasis />
      </InfoList>,
    );
    const terms = screen.getAllByRole("term").map((n) => n.textContent);
    const defs = screen.getAllByRole("definition").map((n) => n.textContent);
    expect(terms).toEqual(["Role", "Total"]);
    expect(defs).toEqual(["Admin", "$1,017.50"]);
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});

describe("<InfoRow money>", () => {
  it("keeps an amount on one line beside a long label", () => {
    render(
      <InfoList>
        <InfoRow label="A very long note that goes on and on" value="$27,003.69" money />
      </InfoList>,
    );
    const value = screen.getByRole("definition");
    expect(value).toHaveTextContent("$27,003.69");
    expect(value.className).toMatch(/money/);
  });
});
