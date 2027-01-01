import { afterEach, describe, expect, it } from "vitest";
import { useState } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { DataTable, type DataColumn, type DataTableProps } from "./DataTable";
import { searchRows, SHORT_LIST } from "./wholeList";
import { useLocalFilters } from "../../lib/useLocalFilters";
import { setLanguage } from "../../i18n";

interface Vendor { id: number; name: string; phone: string; items: number }

const ALL: Vendor[] = [
  { id: 1, name: "José Foods", phone: "555-0101", items: 9 },
  { id: 2, name: "Acme Dairy", phone: "555-0102", items: 40 },
  { id: 3, name: "Borden", phone: "555-0103", items: 3 },
  { id: 4, name: "Coca Cola", phone: "555-0104", items: 12 },
  { id: 5, name: "Dr Pepper", phone: "555-0105", items: 7 },
  { id: 6, name: "Frito Lay", phone: "555-0106", items: 21 },
];

/** Draws its words by itself: nothing of it stands in `render`. */
const Kind = ({ id }: { id: number }) => <em>{id % 2 ? "Food" : "Drinks"}</em>;

const COLUMNS: DataColumn<Vendor>[] = [
  { key: "name", header: "Name", render: (v) => <strong>{v.name}</strong>, sortBy: (v) => v.name },
  { key: "phone", header: "Phone", render: (v) => v.phone },
  { key: "items", header: "Items", align: "right", render: (v) => <span>{v.items}</span>,
    sortBy: (v) => v.items, sortFirst: "desc" },
  { key: "kind", header: "Kind", render: (v) => <Kind id={v.id} />, words: (v) => (v.id % 2 ? "Food" : "Drinks") },
  { key: "actions", header: "", label: "", render: () => <button type="button">Delete</button> },
];

const List = (props: Partial<DataTableProps<Vendor>>) => (
  <DataTable columns={COLUMNS} rows={ALL} rowKey={(v) => v.id} emptyTitle="No vendors yet" {...props} />
);
const names = () => screen.getAllByRole("row").slice(1)
  .map((r) => within(r).getAllByRole("cell")[0].textContent);

afterEach(() => { setLanguage("en"); });

describe("searchRows", () => {
  const found = (q: string) => searchRows(ALL, COLUMNS, q).map((v) => v.id);

  it("finds what a row shows, in any column, with no accents to type", () => {
    expect(found("jose")).toEqual([1]);
    expect(found("JOSÉ")).toEqual([1]);
    expect(found("0104")).toEqual([4]);
    expect(found("drinks")).toEqual([2, 4, 6]);
  });

  it("wants every word, in any order", () => {
    expect(found("lay frito")).toEqual([6]);
    expect(found("frito 0101")).toEqual([]);
  });

  it("does not find the words of the row's buttons", () => {
    expect(found("delete")).toEqual([]);
  });

  it("gives the very same list when nothing is typed", () => {
    expect(searchRows(ALL, COLUMNS, "  ")).toBe(ALL);
  });
});

describe("a <DataTable> that holds its whole list", () => {
  it("has a search box without being asked", async () => {
    const user = userEvent.setup();
    render(<List />);
    expect(names()).toHaveLength(6);
    await user.type(screen.getByRole("searchbox", { name: "Search" }), "dairy");
    expect(names()).toEqual(["Acme Dairy"]);
    expect(screen.getByText("Showing 1–1 of 1")).toBeInTheDocument();
    await user.clear(screen.getByRole("searchbox"));
    expect(names()).toHaveLength(6);
  });

  it("keeps the box when nothing matches, and says so", async () => {
    const user = userEvent.setup();
    render(<List />);
    await user.type(screen.getByRole("searchbox"), "zzz");
    expect(screen.getByText("Nothing matches")).toBeInTheDocument();
    expect(screen.queryByText("No vendors yet")).not.toBeInTheDocument();
    expect(screen.getByRole("searchbox")).toHaveFocus();
  });

  it("shows no box over a list read at a glance, or an empty one", () => {
    const { rerender } = render(<List rows={ALL.slice(0, SHORT_LIST)} />);
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    rerender(<List rows={[]} />);
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    expect(screen.getByText("No vendors yet")).toBeInTheDocument();
  });

  it("keeps the box of a list that gets short while it is searched", async () => {
    const { rerender } = render(<List />);
    await userEvent.setup().type(screen.getByRole("searchbox"), "a");
    rerender(<List rows={ALL.slice(0, 2)} />);
    expect(screen.getByRole("searchbox")).toHaveValue("a");
  });

  it("has none where the page said no, under a totals row, or when its server pages it", () => {
    const { rerender } = render(<List search={false} />);
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    rerender(<List footer={<tr><td>Total</td></tr>} />);
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    rerender(<List page={{ page: 1, totalPages: 9, total: 400, onPage: () => {} }} />);
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
  });

  it("searches with the page's own controls, so the words can live in the address", async () => {
    function Page() {
      const found = useLocalFilters({ q: "cola" });
      return <><List controls={found} /><output>{found.params.q}</output></>;
    }
    render(<Page />);
    expect(names()).toEqual(["Coca Cola"]);
    await userEvent.setup().clear(screen.getByRole("searchbox"));
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    expect(names()).toHaveLength(6);
  });

  it("sorts by a heading, and keeps the page's order until one is pressed", async () => {
    const user = userEvent.setup();
    render(<List />);
    expect(names()[0]).toBe("José Foods");
    expect(screen.queryByRole("button", { name: /Phone/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Items/ }));
    expect(names()[0]).toBe("Acme Dairy");
    expect(screen.getByRole("columnheader", { name: /Items/ })).toHaveAttribute("aria-sort", "descending");
    await user.click(screen.getByRole("button", { name: /Name/ }));
    expect(names()).toEqual(["Acme Dairy", "Borden", "Coca Cola", "Dr Pepper", "Frito Lay", "José Foods"]);
    await user.click(screen.getByRole("button", { name: /Name/ }));
    expect(names()[0]).toBe("José Foods");
  });

  it("sorts what was found, and survives a page that builds its rows each time", async () => {
    const user = userEvent.setup();
    function Page() {
      const [n, setN] = useState(0);
      return (
        <>
          <button type="button" onClick={() => setN(n + 1)}>Again {n}</button>
          <List rows={ALL.map((v) => ({ ...v }))} columns={[...COLUMNS]} />
        </>
      );
    }
    render(<Page />);
    await user.type(screen.getByRole("searchbox"), "drinks");
    await user.click(screen.getByRole("button", { name: /Items/ }));
    await user.click(screen.getByRole("button", { name: "Again 0" }));
    expect(names()).toEqual(["Acme Dairy", "Frito Lay", "Coca Cola"]);
  });

  it("asks in Spanish", () => {
    setLanguage("es");
    render(<List />);
    expect(screen.getByPlaceholderText("Buscar en esta lista")).toBeInTheDocument();
  });
});
