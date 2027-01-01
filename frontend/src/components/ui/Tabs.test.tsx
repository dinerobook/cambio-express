import { useState } from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import { TabsBar, TabsButton, TabsLink } from "./Tabs";

// Gating of TabsLink by permission is pinned in gating.test.tsx;
// here: the active-state contract of both flavors.

describe("<TabsLink>", () => {
  it("marks the tab matching the current URL as active", () => {
    render(
      <MemoryRouter initialEntries={["/settings/general"]}>
        <TabsBar>
          <TabsLink to="/settings/profile">Profile</TabsLink>
          <TabsLink to="/settings/general">General</TabsLink>
        </TabsBar>
      </MemoryRouter>,
    );
    expect(screen.getByRole("tablist")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "General" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("tab", { name: "Profile" })).not.toHaveAttribute("aria-current");
  });

  it("`end` stops a prefix tab from matching its sub-routes", () => {
    render(
      <MemoryRouter initialEntries={["/settings/general"]}>
        <TabsBar>
          <TabsLink to="/settings" end>Overview</TabsLink>
          <TabsLink to="/settings/general">General</TabsLink>
        </TabsBar>
      </MemoryRouter>,
    );
    expect(screen.getByRole("tab", { name: "Overview" })).not.toHaveAttribute("aria-current");
  });
});

describe("<TabsBar tip>", () => {
  it("stays the same strip when only some tabs have a tip, and keeps the cursor", async () => {
    function Page() {
      const [open, setOpen] = useState("a");
      return (
        <TabsBar tip={open === "b" ? "About B." : ""}>
          <TabsButton active={open === "a"} onClick={() => setOpen("a")}>A</TabsButton>
          <TabsButton active={open === "b"} onClick={() => setOpen("b")}>B</TabsButton>
        </TabsBar>
      );
    }
    render(<Page />);
    const [a, b] = screen.getAllByRole("tab");
    expect(screen.queryByRole("button")).toBeNull();
    await userEvent.click(b);
    expect(b).toHaveFocus();
    expect(screen.getByRole("button")).toBeInTheDocument(); // the (i)
    await userEvent.click(a);
    expect(a).toHaveFocus();
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("<TabsButton>", () => {
  it("reflects `active` in aria-selected and fires onClick", async () => {
    const onClick = vi.fn();
    render(
      <TabsBar>
        <TabsButton active onClick={() => {}}>A</TabsButton>
        <TabsButton active={false} onClick={onClick}>B</TabsButton>
      </TabsBar>,
    );
    expect(screen.getByRole("tab", { name: "A" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "B" })).toHaveAttribute("aria-selected", "false");
    await userEvent.click(screen.getByRole("tab", { name: "B" }));
    expect(onClick).toHaveBeenCalledTimes(1);
  });
});

describe("the pill behind the open tab", () => {
  it("slides from one tab to another, and is simply there at first", async () => {
    // jsdom lays nothing out: each tab is 50 wide, in order.
    const width = vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(50);
    const left = vi.spyOn(HTMLElement.prototype, "offsetLeft", "get").mockImplementation(function (this: HTMLElement) {
      return [...this.parentElement!.querySelectorAll("[role=tab]")].indexOf(this) * 50;
    });
    function Page() {
      const [open, setOpen] = useState(1);
      return (
        <TabsBar>
          {["A", "B", "C"].map((name, i) => (
            <TabsButton key={name} active={open === i} onClick={() => setOpen(i)}>{name}</TabsButton>
          ))}
        </TabsBar>
      );
    }
    render(<Page />);
    const pill = screen.getByRole("tablist").firstElementChild as HTMLElement;
    expect(pill).toHaveAttribute("aria-hidden", "true");
    expect(pill.style.left).toBe("50px");
    expect(pill.dataset.slide).toBe("");
    await userEvent.click(screen.getByRole("tab", { name: "C" }));
    await waitFor(() => expect(pill.style.left).toBe("100px"));
    expect(pill.dataset.slide).toBe("right");
    await userEvent.click(screen.getByRole("tab", { name: "A" }));
    await waitFor(() => expect(pill.style.left).toBe("0px"));
    expect(pill.dataset.slide).toBe("left");
    width.mockRestore();
    left.mockRestore();
  });

  it("slides on from the page before when the same strip comes back with the new page", () => {
    const width = vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(50);
    const strip = (names: string[], open: number) => (
      <TabsBar>
        {names.map((n, i) => <TabsButton key={n} active={i === open} onClick={() => {}}>{n}</TabsButton>)}
      </TabsBar>
    );
    const pill = () => screen.getByRole("tablist").firstElementChild as HTMLElement;
    const first = render(strip(["Profile", "Security"], 0));
    first.unmount();
    const second = render(strip(["Profile", "Security"], 1));
    expect(pill().dataset.slide).toBe("right");
    second.unmount();
    render(strip(["Open", "Closed"], 0));
    expect(pill().dataset.slide).toBe("");
    width.mockRestore();
  });

  it("leaves the tab to paint itself where nothing can be measured, and in a wrapped strip", () => {
    const { rerender } = render(<TabsBar><TabsButton active onClick={() => {}}>A</TabsButton></TabsBar>);
    expect(screen.getByRole("tablist")).not.toHaveAttribute("data-pill");
    rerender(<TabsBar wrap><TabsButton active onClick={() => {}}>A</TabsButton></TabsBar>);
    expect(screen.getByRole("tablist").children).toHaveLength(1);
  });
});
