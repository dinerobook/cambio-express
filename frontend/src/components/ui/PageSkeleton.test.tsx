import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { PageSkeleton } from "./PageSkeleton";
import { setLanguage } from "../../i18n";

// The grey outline of a page while it loads (owner, 2026-12-09, after
// the PaceUI study): busy for assistive tech, says "Loading…" to it,
// and draws the title only when the page has not drawn its own.

describe("<PageSkeleton>", () => {
  it("is a busy status that says it is loading", () => {
    render(<PageSkeleton />);
    const status = screen.getByRole("status");
    expect(status).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading…")).toBeInTheDocument();
  });

  it("leaves the title out when the page shows its own", () => {
    const { container, rerender } = render(<PageSkeleton />);
    const withHead = container.querySelectorAll(".ds-skel").length;
    rerender(<PageSkeleton header={false} />);
    expect(container.querySelectorAll(".ds-skel").length).toBe(withHead - 3);
  });

  it("says it in Spanish", () => {
    setLanguage("es");
    try {
      render(<PageSkeleton />);
      expect(screen.getByRole("status")).toHaveTextContent("Cargando…");
    } finally {
      setLanguage("en");
    }
  });
});
