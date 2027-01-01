import { describe, it, expect, vi } from "vitest";
import { useState } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Field } from "./Field";
import { Input } from "./Input";
import { Modal, ModalActions, ConfirmDialog } from "./Modal";
import { ToastProvider, useToast } from "./Toast";

describe("<Modal>", () => {
  it("renders nothing when open=false", () => {
    render(
      <Modal open={false} onClose={() => {}} title="Hidden">
        body
      </Modal>,
    );
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("renders a dialog with the title + body when open=true", () => {
    render(
      <Modal open onClose={() => {}} title="Hello">
        Body content
      </Modal>,
    );
    const dialog = screen.getByRole("dialog");
    expect(dialog).toBeInTheDocument();
    expect(screen.getByText("Hello")).toBeInTheDocument();
    expect(screen.getByText("Body content")).toBeInTheDocument();
  });

  it("opened from a field that is wrong, its own boxes are not wrong", () => {
    render(
      <Field label="Department" error="Pick one" required>
        <Input aria-label="outside" />
        <Modal open onClose={() => {}} title="Add a department">
          <Field label="Name"><Input /></Field>
          <Input aria-label="Code" />
        </Modal>
      </Field>,
    );
    expect(screen.getByLabelText("outside")).toHaveAttribute("aria-invalid", "true");
    for (const box of [screen.getByLabelText("Name"), screen.getByLabelText("Code")]) {
      expect(box).not.toHaveAttribute("aria-invalid");
      expect(box).not.toHaveAttribute("aria-required");
      expect(box).not.toHaveAttribute("aria-describedby");
    }
  });

  it("aria-labelledby wires the dialog to the title node id", () => {
    render(
      <Modal open onClose={() => {}} title="Hello">x</Modal>,
    );
    const dialog = screen.getByRole("dialog");
    const labelledBy = dialog.getAttribute("aria-labelledby");
    expect(labelledBy).toBeTruthy();
    expect(
      document.getElementById(labelledBy as string)?.textContent,
    ).toBe("Hello");
  });

  // People double click a button (owner, 2026-12-29: found on the
  // Schedule): the second press lands on the backdrop, and every Add
  // popup in the app closed the moment it had opened.
  it("stays open for the second press of a double click, then closes on the backdrop", async () => {
    const now = vi.spyOn(performance, "now").mockReturnValue(1000);
    try {
      const user = userEvent.setup({ pointerEventsCheck: 0 });
      function Page() {
        const [open, setOpen] = useState(false);
        return (
          <>
            <button onClick={() => setOpen(true)}>+ Add shift</button>
            <Modal open={open} onClose={() => setOpen(false)} title="Add shift">body</Modal>
          </>
        );
      }
      render(<Page />);
      await user.click(screen.getByRole("button", { name: "+ Add shift" }));
      const backdrop = screen.getByRole("dialog").parentElement as HTMLElement;
      now.mockReturnValue(1400);
      await user.click(backdrop);
      expect(screen.getByRole("dialog")).toBeInTheDocument();
      now.mockReturnValue(1600);
      await user.click(backdrop);
      expect(screen.queryByRole("dialog")).toBeNull();
    } finally {
      now.mockRestore();
    }
  });

  it("a press on a message over it closes nothing", async () => {
    const onClose = vi.fn();
    function Page() {
      const toast = useToast();
      return (
        <Modal open onClose={onClose} title="Add item">
          <button onClick={() => toast({ message: "Cola added" })}>Save</button>
        </Modal>
      );
    }
    const now = vi.spyOn(performance, "now").mockReturnValue(1000);
    try {
      const user = userEvent.setup({ pointerEventsCheck: 0 });
      render(<ToastProvider><Page /></ToastProvider>);
      await user.click(screen.getByRole("button", { name: "Save" }));
      now.mockReturnValue(2000); // no second press of a double click
      const message = screen.getByText("Cola added").parentElement!;
      await user.click(screen.getByText("Cola added"));
      await user.click(message.querySelector("button")!); // its ×
      expect(onClose).not.toHaveBeenCalled();
      await user.click(screen.getByRole("dialog").parentElement!);
      expect(onClose).toHaveBeenCalledTimes(1);
    } finally {
      now.mockRestore();
    }
  });

  it("fires onClose on Escape", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      <Modal open onClose={onClose} title="Closable">body</Modal>,
    );
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });

  describe("gives the cursor back when it closes", () => {
    function Page({ focusAfter, onClosed, autoFocus }: {
      focusAfter?: () => HTMLElement | null; onClosed?: () => void;
      autoFocus?: boolean;
    }) {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>Open it</button>
          <input aria-label="Other" defaultValue="abc" />
          <Modal
            open={open} title="Popup" focusAfter={focusAfter}
            onClose={() => { setOpen(false); onClosed?.(); }}
          >
            <input aria-label="Name" autoFocus={autoFocus} />
          </Modal>
        </>
      );
    }
    const openAndClose = async () => {
      const user = userEvent.setup();
      await user.click(screen.getByRole("button", { name: "Open it" }));
      expect(screen.getByLabelText("Name")).toHaveFocus();
      await user.keyboard("{Escape}");
      expect(screen.queryByRole("dialog")).toBeNull();
    };
    const other = () => screen.getByLabelText<HTMLInputElement>("Other");

    it.each([false, true])("to what opened it (its box takes the cursor itself: %s)", async (autoFocus) => {
      render(<Page autoFocus={autoFocus} />);
      await openAndClose();
      await waitFor(() => expect(screen.getByRole("button", { name: "Open it" })).toHaveFocus());
    });

    it("to the box the page names", async () => {
      render(<Page focusAfter={other} />);
      await openAndClose();
      await waitFor(() => expect(other()).toHaveFocus());
      expect(other().selectionEnd).toBe(3);
    });

    it("not away from where the page put it", async () => {
      render(<Page onClosed={() => { setTimeout(() => other().focus()); }} />);
      await openAndClose();
      await waitFor(() => expect(other()).toHaveFocus());
      await new Promise((done) => { setTimeout(done, 20); });
      expect(other()).toHaveFocus();
    });
  });

  it("has a visible ✕ that closes it, while the first field takes focus", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      <Modal open onClose={onClose} title="With a field">
        <input aria-label="Name" />
      </Modal>,
    );
    // The first field, not the ✕, takes focus when the popup opens.
    expect(screen.getByLabelText("Name")).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Close window" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("starts on the first field, not a label's (i) button before it", () => {
    render(
      <Modal open onClose={() => {}} title="Add an item">
        <p>Scan code <button type="button">(i)</button></p>
        <input aria-label="Scan code" />
      </Modal>,
    );
    expect(screen.getByRole("textbox", { name: "Scan code" })).toHaveFocus();
  });

  it("does not start on a date box, which would open its calendar over the buttons", () => {
    render(
      <Modal open onClose={() => {}} title="Change date">
        <input aria-label="Date" aria-haspopup="dialog" />
        <input aria-label="Note" />
      </Modal>,
    );
    expect(screen.getByLabelText("Note")).toHaveFocus();
  });

  it("focuses the popup itself when its only field is a date box", () => {
    render(
      <Modal open onClose={() => {}} title="Change date">
        <input aria-label="Date" aria-haspopup="dialog" />
      </Modal>,
    );
    expect(screen.getByLabelText("Date")).not.toHaveFocus();
    expect(screen.getByRole("dialog")).toHaveFocus();
  });

  it("draws one button row when the caller already wrapped it in ModalActions", () => {
    render(
      <Modal
        open onClose={() => {}} title="One bar"
        actions={<ModalActions><button type="button">Save</button></ModalActions>}
      >
        body
      </Modal>,
    );
    const save = screen.getByRole("button", { name: "Save" });
    // The Save button's row is a direct child of the card.
    expect(save.parentElement?.parentElement).toBe(screen.getByRole("dialog"));
  });

  it("starts a confirm on its first button, not on the ✕", () => {
    render(
      <ConfirmDialog
        open title="Delete this rule?" message="It stops matching."
        confirmLabel="Delete" onConfirm={() => {}} onCancel={() => {}}
      />,
    );
    expect(screen.getByRole("button", { name: "Close window" })).not.toHaveFocus();
    expect(document.activeElement?.textContent).not.toBe("");
    expect(document.activeElement?.tagName).toBe("BUTTON");
  });

  it("disables the ✕ while the popup is busy", () => {
    render(
      <Modal open onClose={() => {}} title="Busy" disabled>body</Modal>,
    );
    expect(screen.getByRole("button", { name: "Close window" })).toBeDisabled();
  });

  it("does NOT fire onClose on Escape when disabled=true (busy save)", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      <Modal open onClose={onClose} title="Busy" disabled>body</Modal>,
    );
    await user.keyboard("{Escape}");
    expect(onClose).not.toHaveBeenCalled();
  });

  it("traps Tab focus inside the dialog and hides the page behind it", async () => {
    const user = userEvent.setup();
    const { container } = render(
      <>
        <button>Outside</button>
        <Modal open onClose={() => {}} title="Trap test">
          <button>First</button>
          <button>Second</button>
        </Modal>
      </>,
    );
    // Radix marks everything behind the overlay aria-hidden —
    // the page is gone from the accessibility tree while the
    // dialog is open.
    const outside = container.querySelector("button");
    expect(outside).toHaveTextContent("Outside");
    expect(outside?.closest("[aria-hidden='true']")).not.toBeNull();
    // Tab repeatedly — focus must cycle through the dialog's
    // controls and never land on the button behind the overlay.
    for (let i = 0; i < 5; i++) {
      await user.tab();
      expect(outside).not.toHaveFocus();
      const dialog = screen.getByRole("dialog");
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
  });

  it("renders the actions row when actions prop is provided", () => {
    render(
      <Modal
        open onClose={() => {}} title="With actions"
        actions={<button>Save</button>}
      >
        body
      </Modal>,
    );
    expect(screen.getByRole("button", { name: "Save" }))
      .toBeInTheDocument();
  });
});

describe("<ConfirmDialog>", () => {
  it("renders title + message + Cancel + Confirm buttons when open", () => {
    render(
      <ConfirmDialog
        open
        title="Delete?"
        message="This cannot be undone."
        onConfirm={() => {}}
        onCancel={() => {}}
      />,
    );
    expect(screen.getByText("Delete?")).toBeInTheDocument();
    expect(screen.getByText("This cannot be undone.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirm" }))
      .toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" }))
      .toBeInTheDocument();
  });

  it("never nests a block message inside a <p>", () => {
    render(
      <ConfirmDialog
        open
        title="Cancel?"
        message={<><p>First.</p><div>Box.</div></>}
        onConfirm={() => {}}
        onCancel={() => {}}
      />,
    );
    const dialog = screen.getByRole("dialog");
    expect(dialog.querySelector("p p, p div")).toBeNull();
    expect(screen.getByText("Box.")).toBeInTheDocument();
  });

  it("fires onConfirm when Confirm clicked", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(
      <ConfirmDialog
        open
        title="Delete?"
        message="x"
        onConfirm={onConfirm}
        onCancel={() => {}}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onConfirm).toHaveBeenCalled();
  });

  it("fires onCancel when Cancel clicked", async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn();
    render(
      <ConfirmDialog
        open
        title="Delete?"
        message="x"
        onConfirm={() => {}}
        onCancel={onCancel}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalled();
  });

  it("uses custom confirmLabel / cancelLabel when provided", () => {
    render(
      <ConfirmDialog
        open
        title="Disconnect bank?"
        message="x"
        confirmLabel="Disconnect"
        cancelLabel="Keep"
        onConfirm={() => {}}
        onCancel={() => {}}
      />,
    );
    expect(screen.getByRole("button", { name: "Disconnect" }))
      .toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Keep" }))
      .toBeInTheDocument();
  });

  it("disables both buttons + blocks Escape while busy=true", async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn();
    render(
      <ConfirmDialog
        open busy
        title="Saving"
        message="x"
        onConfirm={() => {}}
        onCancel={onCancel}
      />,
    );
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(onCancel).not.toHaveBeenCalled();
  });
});

describe("<ModalActions>", () => {
  it("renders the same row as the Modal actions prop", () => {
    render(
      <>
        <Modal open onClose={() => {}} title="With prop" actions={<button>Prop</button>}>
          body
        </Modal>
        <Modal open onClose={() => {}} title="In a form">
          <form>
            <ModalActions><button>Child</button></ModalActions>
          </form>
        </Modal>
      </>,
    );
    const viaProp = screen.getByText("Prop").parentElement!;
    const viaChild = screen.getByText("Child").parentElement!;
    expect(viaChild.className).toBe(viaProp.className);
    expect(viaChild.className).not.toBe("");
  });
});

describe("where the popup comes from", () => {
  function Page({ button }: { button: boolean }) {
    const [open, setOpen] = useState(false);
    return (
      <>
        {button
          ? <button onClick={() => setOpen(true)}>Add</button>
          : <input aria-label="Name" onKeyDown={() => setOpen(true)} />}
        <Modal open={open} onClose={() => setOpen(false)} title="Add employee">Form</Modal>
      </>
    );
  }

  it("grows out of the button that opened it", async () => {
    const box = vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      return (this.textContent === "Add"
        ? { left: 900, top: 20, width: 100, height: 40 }
        : { left: 300, top: 200, width: 400, height: 300 }) as DOMRect;
    });
    render(<Page button />);
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    const card = screen.getByRole("dialog");
    expect(card).toHaveAttribute("data-grows");
    expect(card.style.getPropertyValue("--from-x")).toBe("450px");
    expect(card.style.getPropertyValue("--from-y")).toBe("-310px");
    box.mockRestore();
  });

  it("opens in its place when no button opened it", async () => {
    render(<Page button={false} />);
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "x");
    expect(screen.getByRole("dialog")).not.toHaveAttribute("data-grows");
  });
});
