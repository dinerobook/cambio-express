import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Modal } from "./Modal";
import { RowActions } from "./RowActions";

// jsdom moves nothing, and then no picture is left. These give it a
// closing movement that ends when the test says so.
let finish: () => void;
function movable() {
  const finished = new Promise<void>((done) => { finish = done; });
  Element.prototype.getAnimations = () => [{ finished } as unknown as Animation];
}
const picture = () => document.querySelector<HTMLElement>("[data-leaves]");

function Page({ onSave = () => {} }: { onSave?: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Edit</button>
      <Modal open={open} title="Edit rent" onClose={() => setOpen(false)}>
        <input aria-label="Amount" />
        <label><input type="radio" name="paid" defaultChecked />Card</label>
        <button onClick={() => { onSave(); setOpen(false); }}>Save</button>
      </Modal>
    </>
  );
}

describe("what closes leaves a picture that fades", () => {
  afterEach(async () => {
    cleanup();
    await Promise.resolve();
    delete (Element.prototype as { getAnimations?: unknown }).getAnimations;
    picture()?.remove();
  });

  it("the popup is gone at once; its picture follows", async () => {
    movable();
    render(<Page />);
    await userEvent.click(screen.getByText("Edit"));
    expect(picture()).toBeNull();
    await userEvent.type(screen.getByLabelText("Amount"), "1200");
    await userEvent.click(screen.getByText("Save"));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const left = picture()!;
    expect(left.inert).toBe(true);
    expect(left).toHaveAttribute("aria-hidden", "true");
    expect(left.querySelector("input")!.value).toBe("1200");
    // Nothing in it can be found, or takes a tick from a real radio.
    expect(left.querySelectorAll("[id], [name], [role]")).toHaveLength(0);

    finish();
    await expect.poll(picture).toBeNull();
  });

  it("opens again while the last picture is still closing", async () => {
    movable();
    render(<Page />);
    await userEvent.click(screen.getByText("Edit"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.click(screen.getByText("Edit"));
    expect(screen.getByRole("dialog", { name: "Edit rent" })).toBeInTheDocument();
    finish();
    await expect.poll(picture).toBeNull();
    expect(screen.getByRole("dialog", { name: "Edit rent" })).toBeInTheDocument();
  });

  it("the phone's action sheet closes the same way", async () => {
    movable();
    render(<RowActions actions={[{ label: "Hide", onClick: () => {} }]} />);
    await userEvent.click(screen.getByRole("button", { name: /Actions/, hidden: true }));
    await userEvent.click(screen.getByRole("dialog").querySelector("button")!);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(picture()).not.toBeNull();
    finish();
  });

  it("leaves nothing where nothing moves, or when the page itself goes", async () => {
    const { unmount } = render(<Page />);
    await userEvent.click(screen.getByText("Edit"));
    await userEvent.click(screen.getByText("Save"));
    expect(picture()).toBeNull();
    unmount();
    expect(picture()).toBeNull();
  });
});
