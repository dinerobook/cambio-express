import { beforeAll, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";

import { CommandPalette } from "./CommandPalette";
import { SearchButton } from "./SearchButton";

// The top bar's Search pages button opens the same palette as Ctrl K
// (owner, 2026-12-09: the palette existed but nobody could see it).

// cmdk scrolls the picked row into view; jsdom has no layout.
beforeAll(() => { Element.prototype.scrollIntoView = vi.fn(); });

describe("<SearchButton>", () => {
  it("opens the page search and shows the shortcut", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <SearchButton />
          <CommandPalette />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const button = screen.getByRole("button", { name: "Search pages" });
    expect(button).toHaveAttribute("aria-keyshortcuts");
    expect(button).toHaveTextContent(/K$/);
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    await userEvent.click(button);
    expect(await screen.findByRole("combobox")).toBeInTheDocument();
  });
});
