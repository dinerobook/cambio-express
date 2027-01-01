import { afterEach, describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { DataTable } from "./DataTable";
import { useLocalFilters } from "../../lib/useLocalFilters";
import { pickFilter } from "../../test/filters";
import { setLanguage } from "../../i18n";

const ROWS = [{ id: 1, name: "Ana", kind: "a" }];

function List({ rows = ROWS, noMatchTitle }: { rows?: typeof ROWS; noMatchTitle?: string }) {
  const filters = useLocalFilters({ q: "", kind: "" });
  const { q, kind } = filters.params;
  return (
    <DataTable
      controls={filters} search="Name"
      filters={[{ key: "kind", label: "Kind", options: [{ value: "a", label: "A" }, { value: "b", label: "B" }] }]}
      columns={[{ key: "name", header: "Name", render: (r) => r.name }]}
      rows={rows.filter((r) => r.name.includes(q) && (!kind || r.kind === kind))}
      rowKey={(r) => r.id}
      emptyTitle="No people yet" emptyBody="Add the first one."
      emptyCta={<button type="button">+ Add person</button>}
      noMatchTitle={noMatchTitle}
    />
  );
}

afterEach(() => { setLanguage("en"); });

describe("an empty <DataTable>", () => {
  it("says what the list is missing, with its button, when nothing is searched", () => {
    render(<List rows={[]} />);
    expect(screen.getByText("No people yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Add person" })).toBeInTheDocument();
    expect(screen.queryByText("Nothing matches")).not.toBeInTheDocument();
  });

  it("says nothing matches while a search is on, and goes back when it is cleared", async () => {
    const user = userEvent.setup();
    render(<List />);
    await user.type(screen.getByRole("searchbox"), "zz");
    expect(screen.getByText("Nothing matches")).toBeInTheDocument();
    expect(screen.queryByText("No people yet")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ Add person" })).not.toBeInTheDocument();
    await user.clear(screen.getByRole("searchbox"));
    expect(screen.getByText("Ana")).toBeInTheDocument();
  });

  it("says nothing matches while a filter is on", async () => {
    render(<List />);
    await pickFilter("Kind", "b");
    expect(screen.getByText("Nothing matches")).toBeInTheDocument();
    expect(screen.getByText("Try other words, or take a filter off.")).toBeInTheDocument();
  });

  it("uses the page's own words where the answer is news", async () => {
    render(<List noMatchTitle="Nobody is late" />);
    await pickFilter("Kind", "b");
    expect(screen.getByText("Nobody is late")).toBeInTheDocument();
    expect(screen.queryByText("Try other words, or take a filter off.")).not.toBeInTheDocument();
  });

  it("speaks Spanish", async () => {
    setLanguage("es");
    render(<List />);
    await userEvent.setup().type(screen.getByRole("searchbox"), "zz");
    expect(screen.getByText("Nada coincide")).toBeInTheDocument();
  });
});
