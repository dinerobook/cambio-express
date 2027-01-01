import { beforeEach, describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, Link, Outlet, RouterProvider, useNavigate } from "react-router-dom";

import { PageCrumbs } from "../components/PageCrumbs";
import { PlacesHost } from "../components/PlacesHost";
import { DataTable, TabsBar, TabsLink } from "../components/ui";
import { ToastProvider } from "../components/ui/Toast";
import { setCurrentIdentity } from "./auth";
import { cameFrom, leftAt, START_HERE } from "./places";
import { useUrlFilterState } from "./useUrlFilterState";
import { TEST_ADMIN } from "../test/setup";

// Going back lands where the person left (owner, 2026-12-30;
// UI-STANDARDS §7b "Going back"), through the real router, the real
// trail and the real table.

function Transfers() {
  const filters = useUrlFilterState({ q: "", status: "" });
  const navigate = useNavigate();
  return (
    <>
      <PageCrumbs />
      <button type="button" onClick={() => filters.setParam("status", "Sent")}>Only sent</button>
      <DataTable
        columns={[{ key: "name", header: "Name", render: (r: { id: number }) => `Person ${r.id}` }]}
        rows={[{ id: 1 }, { id: 2 }]} rowKey={(r) => r.id} emptyTitle="None"
        onRowClick={(r) => { void navigate(`/transfers/${r.id}`); }}
        rowLabel={(r) => `Open ${r.id}`}
      />
      <Link to="/transfers/new">New</Link>
    </>
  );
}

function Transfer() {
  const navigate = useNavigate();
  return (
    <>
      <PageCrumbs current="Transfer #2" />
      <button type="button" onClick={() => { void navigate(leftAt("/transfers"), { replace: true }); }}>
        Delete
      </button>
      <Link to="/customers">Customer</Link>
    </>
  );
}

function open(at: string) {
  const router = createMemoryRouter([{
    element: (
      <ToastProvider>
        <PlacesHost />
        <nav>
          <Link to="/transfers" state={START_HERE}>Sidebar transfers</Link>
        </nav>
        <Outlet />
      </ToastProvider>
    ),
    children: [
      { path: "/transfers", element: <Transfers /> },
      { path: "/transfers/new", element: <><PageCrumbs current="New" /><Link to="/transfers/2">Saved</Link></> },
      { path: "/transfers/:id", element: <Transfer /> },
      { path: "/customers", element: <><PageCrumbs /><Link to="/transactions/items">Items</Link></> },
      { path: "/transactions/items", element: <PageCrumbs tab current="Items" /> },
      {
        path: "/return-checks/*",
        element: (
          <>
            <PageCrumbs />
            <TabsBar>
              <TabsLink to="/return-checks" end>Checks</TabsLink>
              <TabsLink to="/return-checks/batches">Batches</TabsLink>
            </TabsBar>
          </>
        ),
      },
    ],
  }], { initialEntries: [at] });
  render(<RouterProvider router={router} />);
  return () => router.state.location.pathname + router.state.location.search;
}

const back = (page: string) => screen.getByRole("link", { name: `Back to ${page}` });
const noBack = () => expect(screen.queryByRole("link", { name: /^Back to/ })).toBeNull();

describe("going back", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    setCurrentIdentity(TEST_ADMIN);
  });

  it("returns to the list with its filters, on the row that was opened", async () => {
    const at = open("/transfers?q=ana&page=2");
    noBack();
    await userEvent.click(screen.getByRole("button", { name: "Only sent" }));
    await userEvent.click(screen.getByRole("button", { name: "Open 2" }));
    await userEvent.click(back("Transfers"));
    expect(at()).toBe("/transfers?q=ana&status=Sent");
    await waitFor(() => expect(screen.getByRole("button", { name: "Open 2" }).className)
      .toMatch(/leftHere/));
    expect(screen.getByRole("button", { name: "Open 1" }).className).not.toMatch(/leftHere/);
    noBack();
  });

  it("the trail and a deleted record go back the same way", async () => {
    const at = open("/transfers?status=Sent");
    await userEvent.click(screen.getByRole("button", { name: "Open 2" }));
    await userEvent.click(screen.getByRole("link", { name: "Transfers" }));
    expect(at()).toBe("/transfers?status=Sent");
    await userEvent.click(screen.getByRole("button", { name: "Open 2" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(at()).toBe("/transfers?status=Sent");
    noBack();
  });

  it("goes back one page at a time, each as it was left", async () => {
    const at = open("/transfers?status=Sent");
    await userEvent.click(screen.getByRole("button", { name: "Open 2" }));
    await userEvent.click(screen.getByRole("link", { name: "Customer" }));
    await userEvent.click(back("Transfer #2"));
    expect(at()).toBe("/transfers/2");
    await userEvent.click(back("Transfers"));
    expect(at()).toBe("/transfers?status=Sent");
  });

  it("starts fresh from the sidebar", async () => {
    const at = open("/transfers?status=Sent");
    await userEvent.click(screen.getByRole("button", { name: "Open 2" }));
    await userEvent.click(screen.getByRole("link", { name: "Sidebar transfers" }));
    expect(at()).toBe("/transfers");
    noBack();
  });

  it("skips the form that made the record", async () => {
    const at = open("/transfers?status=Sent");
    await userEvent.click(screen.getByRole("link", { name: "New" }));
    await userEvent.click(screen.getByRole("link", { name: "Saved" }));
    await userEvent.click(back("Transfers"));
    expect(at()).toBe("/transfers?status=Sent");
  });

  it("does not count a page's tabs as steps", async () => {
    open("/return-checks");
    await userEvent.click(screen.getByRole("tab", { name: "Batches" }));
    noBack();
  });

  it("offers a tab no way back to its own page, only to where the person was", async () => {
    open("/transactions/items");
    noBack();
  });

  it("goes back from a tab to the page that opened it", async () => {
    const at = open("/customers");
    await userEvent.click(screen.getByRole("link", { name: "Items" }));
    await userEvent.click(back("Customers"));
    expect(at()).toBe("/customers");
  });

  it("leads to the page above when the record was opened by its address", async () => {
    const at = open("/transfers/2");
    await userEvent.click(back("Transfers"));
    expect(at()).toBe("/transfers");
    // The way up is not a step: no "Back to Transfer #2" on the list.
    noBack();
    expect(cameFrom("/x")).toBe("/x");
  });

  it("a record deleted after opening by its address is not gone back to", async () => {
    const at = open("/transfers/2");
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(at()).toBe("/transfers");
    noBack();
  });

  it("keeps one person's places from the next, and survives junk", () => {
    window.sessionStorage.setItem("db-places:1:1", JSON.stringify([{ path: "/transfers", search: "?q=ana" }]));
    expect(leftAt("/transfers")).toBe("/transfers?q=ana");
    setCurrentIdentity({ ...TEST_ADMIN, user_id: 2 });
    expect(leftAt("/transfers")).toBe("/transfers");
    window.sessionStorage.setItem("db-places:2:1", "{oops");
    expect(leftAt("/transfers")).toBe("/transfers");
  });

  it("goes back to one tab only when that tab is what was left", () => {
    window.sessionStorage.setItem("db-places:1:1",
      JSON.stringify([{ path: "/price-book", search: "?tab=stock&q=cola" }]));
    expect(leftAt("/price-book?tab=stock")).toBe("/price-book?tab=stock&q=cola");
    expect(leftAt("/price-book?tab=checks")).toBe("/price-book?tab=checks");
  });
});
