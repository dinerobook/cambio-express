import { useState } from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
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
