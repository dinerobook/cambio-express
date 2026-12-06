import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { NavigateToAdd } from "./NavigateToAdd";

// An old /…/new address now lands on the list (or the batch) with the
// Add popup open (owner, 2026-12-04; UI-STANDARDS "Popup or page").

function Where() {
  const loc = useLocation();
  return <div>at {loc.pathname}{loc.search}</div>;
}

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/employees/new" element={<NavigateToAdd to="/employees" />} />
        <Route
          path="/return-checks/new"
          element={<NavigateToAdd to="/return-checks" batchBase="/return-checks/batches" />}
        />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("NavigateToAdd", () => {
  it("sends /employees/new to the list with the popup open", () => {
    renderAt("/employees/new");
    expect(screen.getByText("at /employees?add=1")).toBeInTheDocument();
  });

  it("sends /return-checks/new to the list", () => {
    renderAt("/return-checks/new");
    expect(screen.getByText("at /return-checks?add=1")).toBeInTheDocument();
  });

  it("sends /return-checks/new?batch=7 to that batch", () => {
    renderAt("/return-checks/new?batch=7");
    expect(screen.getByText("at /return-checks/batches/7?add=1")).toBeInTheDocument();
  });
});
