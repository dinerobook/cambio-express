import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";

import { setCurrentIdentity } from "../../lib/auth";
import { TEST_ADMIN } from "../../test/setup";
import { AddMenu } from "./AddMenu";

const ITEMS = [
  { label: "New transfer", to: "/transfers/new" },
  { label: "New ACH batch", to: "/batches/new" },
  { label: "New returned check", to: "/return-checks?add=1", perm: "return_checks.create" },
];

function Where() {
  const { pathname, search } = useLocation();
  return <output>{pathname + search}</output>;
}

function show(permissions: string[], menuOnly = false) {
  setCurrentIdentity({ ...TEST_ADMIN, role: "employee", permissions });
  return render(
    <MemoryRouter initialEntries={["/dashboard"]}>
      <AddMenu items={ITEMS} menuOnly={menuOnly} /><Where />
    </MemoryRouter>,
  );
}

const ALL = ["transfers.create", "batches.create", "return_checks.read", "return_checks.create"];

describe("<AddMenu>", () => {
  beforeEach(() => { setCurrentIdentity(TEST_ADMIN); });

  it("opens into its entries and goes where the pick says", async () => {
    show(ALL);
    await userEvent.click(screen.getByRole("button", { name: "New" }));
    expect(screen.getAllByRole("menuitem").map((i) => i.textContent))
      .toEqual(["New", "New transfer", "New ACH batch", "New returned check"]);
    await userEvent.click(screen.getByRole("menuitem", { name: "New returned check" }));
    expect(screen.getByText("/return-checks?add=1")).toBeInTheDocument();
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("stays open when the press that opened it is let go over it", async () => {
    show(ALL);
    await userEvent.pointer({ keys: "[MouseLeft>]", target: screen.getByRole("button", { name: "New" }) });
    fireEvent.pointerUp(screen.getByRole("menuitem", { name: "Close" }));
    expect(screen.getByRole("menu")).toBeInTheDocument();
  });

  // jsdom does no hit testing, so the click of a tap is sent to where a
  // phone sends it: to whatever lies there once the finger is up.
  it("a tap opens it on the click, not before, and it stays open", () => {
    show(ALL);
    const button = screen.getByRole("button", { name: "New" });
    fireEvent.pointerDown(button, { button: 0, pointerType: "touch" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    fireEvent.pointerUp(button, { button: 0, pointerType: "touch" });
    fireEvent.click(button);
    expect(screen.getByRole("menu")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("menuitem", { name: "Close" }));
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("knows where the button lies in it, wherever the page put the button", async () => {
    // A phone: the button stands left, so the menu cannot end where it
    // does and is moved over. It opened and closed beside the button
    // (owner's phone, 2027-01-01).
    vi.spyOn(document.documentElement, "clientWidth", "get").mockReturnValue(390);
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(224);
    const at = vi.spyOn(HTMLButtonElement.prototype, "getBoundingClientRect");
    const placed = async (left: number, right: number) => {
      at.mockReturnValue({ left, right } as DOMRect);
      const { unmount } = show(ALL);
      await userEvent.click(screen.getByRole("button", { name: "New" }));
      const { style } = screen.getByRole("menu");
      const where = [style.getPropertyValue("--from-left"), style.getPropertyValue("--from-right")];
      unmount();
      return where;
    };
    expect(await placed(104, 190)).toEqual(["96px", "42px"]);
    expect(await placed(280, 366)).toEqual(["138px", "0px"]);
    vi.restoreAllMocks();
  });

  it("closes from its own top row and with Escape, going nowhere", async () => {
    show(ALL);
    const button = screen.getByRole("button", { name: "New" });
    await userEvent.click(button);
    await userEvent.click(screen.getByRole("menuitem", { name: "Close" }));
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    await userEvent.click(button);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(button).toHaveFocus();
    expect(screen.getByText("/dashboard")).toBeInTheDocument();
  });

  it("leaves out what the person may not add", async () => {
    show(["transfers.create", "batches.create", "return_checks.read"]);
    await userEvent.click(screen.getByRole("button", { name: "New" }));
    expect(screen.queryByRole("menuitem", { name: "New returned check" })).not.toBeInTheDocument();
  });

  it("is a plain button for one thing, unless the page has its own", () => {
    const { unmount } = show(["transfers.create"]);
    expect(screen.getByRole("link", { name: "+ New transfer" })).toHaveAttribute("href", "/transfers/new");
    unmount();
    show(["transfers.create"], true);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("is not there when there is nothing to add", () => {
    show([]);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});
