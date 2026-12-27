import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { showFirstError } from "./showFirstError";

function draw(html: string) {
  document.body.innerHTML = `<form>${html}</form>`;
  return document.querySelector("form")!.firstElementChild;
}

describe("showFirstError", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    document.body.innerHTML = "";
  });

  it("goes to the first wrong box before the message", () => {
    draw('<input aria-invalid="true"><div data-save-error tabindex="-1">No</div>');
    showFirstError();
    vi.runAllTimers();
    expect(document.querySelector("input")).toHaveFocus();
  });

  it("finds a message that is drawn after it was called", () => {
    draw("");
    showFirstError();
    vi.advanceTimersByTime(300);
    const message = draw('<div data-save-error tabindex="-1">Refused</div>');
    vi.advanceTimersByTime(30);
    expect(message).toHaveFocus();
  });

  it("stops looking when nothing is drawn", () => {
    draw("");
    showFirstError();
    vi.advanceTimersByTime(3000);
    expect(vi.getTimerCount()).toBe(0);
    // Later messages are not its own.
    const later = draw('<div data-save-error tabindex="-1">Other</div>');
    vi.advanceTimersByTime(3000);
    expect(later).not.toHaveFocus();
  });
});
