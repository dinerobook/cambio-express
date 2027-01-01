import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { PageState } from "./PageState";
import { ErrorState } from "./ui";

function show(page: React.ReactNode) {
  render(<MemoryRouter initialEntries={["/transfers/12"]}>{page}</MemoryRouter>);
}

describe("<PageState>", () => {
  it("shows the title and the trail over a loading outline", () => {
    show(<PageState current="Transfer #12" title="Transfer #12" />);
    expect(screen.getByRole("heading", { level: 1, name: "Transfer #12" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: /breadcrumb/i })).toHaveTextContent("Transfer #12");
    expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
  });

  it("keeps them over an error, and shows no outline", () => {
    show(
      <PageState current="Transfer #12" title="Transfer #12">
        <ErrorState message="Could not load it." />
      </PageState>,
    );
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Transfer #12");
    expect(screen.getByRole("navigation", { name: /breadcrumb/i })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Could not load it.");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("takes the page's own width", () => {
    show(<PageState title="Edit" maxWidth="44rem" />);
    expect(screen.getByRole("main")).toHaveStyle({ maxWidth: "44rem" });
  });
});
