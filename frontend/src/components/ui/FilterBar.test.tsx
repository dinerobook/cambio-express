import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { FilterBar, type ListFilter } from "./FilterBar";
import { useLocalFilters } from "../../lib/useLocalFilters";
import { openFilters, pickFilter } from "../../test/filters";
import { englishLeftovers } from "../../test/i18n";
import { setLanguage } from "../../i18n";

type Key = "status" | "low" | "from" | "to";
const FILTERS: ListFilter<Key>[] = [
  {
    key: "status", label: "Status", any: "All statuses",
    options: [{ value: "sent", label: "Sent" }, { group: "Closed", options: [{ value: "void", label: "Voided" }] }],
  },
  { type: "tick", key: "low", label: "Running low only" },
  { type: "dates", from: "from", to: "to", label: "Posted" },
];
const NONE = { q: "", status: "", low: "", from: "", to: "" };

function List({ start = {}, seen, searchLabel }: {
  start?: Partial<typeof NONE>; seen?: (p: typeof NONE) => void; searchLabel?: string;
}) {
  const [first] = useState({ ...NONE, ...start });
  const controls = useLocalFilters(first);
  seen?.(controls.params);
  return (
    <FilterBar
      controls={controls} search="Name or number" searchLabel={searchLabel}
      filters={FILTERS} tools={<span>Tool</span>} actions={<button type="button">Export</button>}
    />
  );
}

afterEach(() => { setLanguage("en"); });

describe("<FilterBar>", () => {
  it("is one row: search, Filters, the list's tools and its actions", async () => {
    const seen = vi.fn();
    const { container } = render(<List seen={seen} searchLabel="Search people" />);
    const bar = container.querySelector("[data-filter-bar]") as HTMLElement;
    expect(within(bar).getByRole("button", { name: "Filters" })).toBeInTheDocument();
    expect(within(bar).getByText("Tool")).toBeInTheDocument();
    expect(within(bar).getByRole("button", { name: "Export" })).toBeInTheDocument();
    // Nothing is on: no second line.
    expect(screen.queryByRole("list")).toBeNull();
    await userEvent.type(screen.getByRole("searchbox", { name: "Search people" }), "ana");
    expect(seen).toHaveBeenLastCalledWith(expect.objectContaining({ q: "ana" }));
  });

  it("applies a filter at once, counts it and shows it as a tag that takes it off", async () => {
    const seen = vi.fn();
    render(<List seen={seen} />);
    await pickFilter("Status", "void");
    expect(seen).toHaveBeenLastCalledWith(expect.objectContaining({ status: "void" }));
    expect(screen.getByRole("button", { name: "Filters, 1 on" })).toBeInTheDocument();
    const tags = screen.getByRole("list", { name: "Filters that are on" });
    expect(tags).toHaveTextContent("Status: Voided");
    await userEvent.click(within(tags).getByRole("button", { name: "Remove filter: Status: Voided" }));
    expect(seen).toHaveBeenLastCalledWith(NONE);
    expect(screen.queryByRole("list")).toBeNull();
  });

  it("ticks an on / off filter", async () => {
    const seen = vi.fn();
    render(<List seen={seen} />);
    await userEvent.click(within(await openFilters()).getByLabelText("Running low only"));
    expect(seen).toHaveBeenLastCalledWith(expect.objectContaining({ low: "1" }));
    await userEvent.click(screen.getByLabelText("Running low only"));
    expect(seen).toHaveBeenLastCalledWith(NONE);
  });

  it("clears every filter in one go and leaves the search", async () => {
    const seen = vi.fn();
    render(<List seen={seen} start={{ q: "ana", status: "sent", low: "1", from: "2026-10-01" }} />);
    expect(screen.getByText("Posted: from Oct 1, 2026")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear all" }));
    expect(seen).toHaveBeenLastCalledWith({ ...NONE, q: "ana" });
  });

  it("a press beside the open filters lands on nothing of the page", async () => {
    render(<List />);
    expect(document.querySelector(".ds-press-catcher")).toBeNull();
    await openFilters();
    await userEvent.click(document.querySelector(".ds-press-catcher")!);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.querySelector(".ds-press-catcher")).toBeNull();
  });

  it("asks the list for whole days only", async () => {
    const seen = vi.fn();
    render(<List seen={seen} />);
    const from = within(await openFilters()).getByLabelText("From");
    fireEvent.change(from, { target: { value: "2026-1" } });
    expect(from).toHaveValue("2026-1");
    expect(seen.mock.calls.every(([p]) => p.from === "")).toBe(true);
    fireEvent.change(from, { target: { value: "2026-10-05" } });
    expect(seen).toHaveBeenLastCalledWith(expect.objectContaining({ from: "2026-10-05" }));
    fireEvent.change(from, { target: { value: "" } });
    expect(seen).toHaveBeenLastCalledWith(NONE);
  });

  it("says the days of a range, and an end alone", () => {
    const { unmount } = render(<List start={{ from: "2026-10-01", to: "2026-10-13" }} />);
    expect(screen.getByText("Posted: Oct 1, 2026 – Oct 13, 2026")).toBeInTheDocument();
    unmount();
    render(<List start={{ to: "2026-10-13" }} />);
    expect(screen.getByText("Posted: until Oct 13, 2026")).toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    render(<List start={{ status: "sent", low: "1" }} />);
    await openFilters();
    expect(englishLeftovers(document.body, ["filter."])).toEqual([]);
  });
});
