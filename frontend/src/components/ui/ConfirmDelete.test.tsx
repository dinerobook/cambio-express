import { useState } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ConfirmDelete, ToastProvider } from ".";
import { ApiError } from "../../lib/api";

// The one Delete dialog. Pinned: nothing is deleted before the yes, a
// refusal shows inside the dialog and leaves it open, the item is gone
// from the page only after a delete that worked.

function Page({ run, onDone }: {
  run: (item: { name: string }) => Promise<unknown>; onDone: () => void;
}) {
  const [item, setItem] = useState<{ name: string } | null>(null);
  return (
    <ToastProvider>
      <button type="button" onClick={() => setItem({ name: "Cola" })}>Ask</button>
      <ConfirmDelete
        item={item}
        title={(i) => `Delete ${i.name}?`}
        message={() => "It leaves the list."}
        run={run}
        done={(i) => `${i.name} deleted.`}
        failed="Could not delete it."
        onDone={onDone}
        onClose={() => setItem(null)}
      />
    </ToastProvider>
  );
}

async function ask(run: (item: { name: string }) => Promise<unknown>) {
  const onDone = vi.fn();
  render(<Page run={run} onDone={onDone} />);
  expect(screen.queryByRole("dialog")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
  return { onDone, dialog: within(await screen.findByRole("dialog", { name: "Delete Cola?" })) };
}

describe("ConfirmDelete", () => {
  it("deletes only on the yes, then closes and says so", async () => {
    const run = vi.fn().mockResolvedValue({ ok: true });
    const { onDone, dialog } = await ask(run);
    expect(run).not.toHaveBeenCalled();
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(run).toHaveBeenCalledWith({ name: "Cola" });
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Cola deleted.")).toBeInTheDocument();
  });

  it("Cancel deletes nothing", async () => {
    const run = vi.fn();
    const { onDone, dialog } = await ask(run);
    await userEvent.click(dialog.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(run).not.toHaveBeenCalled();
    expect(onDone).not.toHaveBeenCalled();
  });

  it("shows a refusal in the dialog, and forgets it the next time", async () => {
    const run = vi.fn()
      .mockRejectedValueOnce(new ApiError(409, "Two packs are open.", {}))
      .mockRejectedValueOnce(new Error("network"));
    const { onDone, dialog } = await ask(run);
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("Two packs are open.");
    expect(onDone).not.toHaveBeenCalled();
    await userEvent.click(dialog.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    const again = within(await screen.findByRole("dialog"));
    expect(again.queryByRole("alert")).toBeNull();
  });
});
