import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { SearchInput } from "./SearchInput";

// The one search box: named for a screen reader, hands on what is
// typed, and Enter never sends the form it sits in.

function Box({ label, onSubmit }: { label?: string; onSubmit?: () => void }) {
  const [q, setQ] = useState("");
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSubmit?.(); }}>
      <SearchInput value={q} onChange={setQ} placeholder="Name or phone" label={label} />
      <output>{q}</output>
    </form>
  );
}

describe("<SearchInput>", () => {
  it("is a search box named Search, or by its label", () => {
    const { rerender } = render(<Box />);
    expect(screen.getByRole("searchbox", { name: "Search" })).toHaveAttribute("placeholder", "Name or phone");
    rerender(<Box label="Search reports" />);
    expect(screen.getByRole("searchbox", { name: "Search reports" })).toBeInTheDocument();
  });

  it("hands on what is typed, and Enter does not send the form", async () => {
    const onSubmit = vi.fn();
    render(<Box onSubmit={onSubmit} />);
    await userEvent.type(screen.getByRole("searchbox"), "ana{Enter}");
    expect(screen.getByRole("status")).toHaveTextContent("ana");
    expect(onSubmit).not.toHaveBeenCalled();
  });
});
