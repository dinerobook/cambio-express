import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, act, fireEvent, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ToastProvider, useToast } from "./Toast";

// Tiny inline trigger so each test can push a toast with custom
// input.  Avoids re-declaring it per case.
function Trigger({ message, duration }: { message: string; duration?: number }) {
  const toast = useToast();
  return (
    <button onClick={() => toast({ message, duration })}>push</button>
  );
}

describe("<ToastProvider> + useToast", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("renders a toast when the hook pushes one", async () => {
    const user = userEvent.setup({
      advanceTimers: vi.advanceTimersByTime.bind(vi),
    });
    render(
      <ToastProvider>
        <Trigger message="Profile saved." />
      </ToastProvider>,
    );
    await user.click(screen.getByText("push"));
    expect(screen.getByText("Profile saved.")).toBeInTheDocument();
  });

  it("auto-dismisses after the duration elapses", async () => {
    const user = userEvent.setup({
      advanceTimers: vi.advanceTimersByTime.bind(vi),
    });
    render(
      <ToastProvider>
        <Trigger message="Goodbye." duration={1000} />
      </ToastProvider>,
    );
    await user.click(screen.getByText("push"));
    expect(screen.getByText("Goodbye.")).toBeInTheDocument();
    act(() => {
      vi.advanceTimersByTime(1100);
    });
    await waitFor(() => {
      expect(screen.queryByText("Goodbye.")).toBeNull();
    });
  });

  it("does NOT auto-dismiss when duration is 0 (sticky)", async () => {
    const user = userEvent.setup({
      advanceTimers: vi.advanceTimersByTime.bind(vi),
    });
    render(
      <ToastProvider>
        <Trigger message="Sticky." duration={0} />
      </ToastProvider>,
    );
    await user.click(screen.getByText("push"));
    act(() => {
      vi.advanceTimersByTime(10_000);
    });
    expect(screen.getByText("Sticky.")).toBeInTheDocument();
  });

  it("dismisses on × button click", async () => {
    const user = userEvent.setup({
      advanceTimers: vi.advanceTimersByTime.bind(vi),
    });
    render(
      <ToastProvider>
        <Trigger message="Click me away." duration={0} />
      </ToastProvider>,
    );
    await user.click(screen.getByText("push"));
    await user.click(screen.getByLabelText("Dismiss"));
    await waitFor(() => {
      expect(screen.queryByText("Click me away.")).toBeNull();
    });
  });

  it("closes the one that is closed, not another of the same moment", async () => {
    // The id was the clock plus a draw of 1,000: two could have the same.
    vi.spyOn(Math, "random").mockReturnValue(0.5);
    vi.spyOn(Date, "now").mockReturnValue(1_800_000_000_000);
    render(
      <ToastProvider>
        <Trigger message="Cola removed." duration={0} />
        <Trigger message="Milk removed." duration={0} />
      </ToastProvider>,
    );
    screen.getAllByText("push").forEach((button) => fireEvent.click(button));
    fireEvent.click(screen.getAllByRole("button", { name: "Dismiss" })[0]);
    act(() => { vi.advanceTimersByTime(300); });
    expect(screen.queryByText("Cola removed.")).toBeNull();
    expect(screen.getByText("Milk removed.")).toBeInTheDocument();
    vi.restoreAllMocks();
  });

  it("throws if useToast is called outside ToastProvider", () => {
    function Orphan() {
      useToast();
      return null;
    }
    // Silence React's expected-render-error noise for this case.
    const err = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<Orphan />)).toThrow(
      /requires <ToastProvider>/,
    );
    err.mockRestore();
  });
});

describe("toast action", () => {
  function ActionTrigger({ onUndo }: { onUndo: () => void }) {
    const toast = useToast();
    return (
      <button onClick={() => toast({
        message: "Dismissed for today.", tone: "info",
        action: { label: "Undo", onClick: onUndo },
      })}>push</button>
    );
  }

  it("runs the action once and closes the toast", async () => {
    const user = userEvent.setup();
    const onUndo = vi.fn();
    render(
      <ToastProvider>
        <ActionTrigger onUndo={onUndo} />
      </ToastProvider>,
    );
    await user.click(screen.getByText("push"));
    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(onUndo).toHaveBeenCalledTimes(1);
    await waitFor(() => {
      expect(screen.queryByText("Dismissed for today.")).toBeNull();
    });
  });

  it("renders no action button when none is given", async () => {
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <Trigger message="Saved." />
      </ToastProvider>,
    );
    await user.click(screen.getByText("push"));
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });
});
