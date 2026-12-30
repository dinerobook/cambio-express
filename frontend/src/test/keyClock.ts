import { vi } from "vitest";

// When a key was pressed, by a clock of its own, ten milliseconds after
// the last one: a test on a busy computer makes no pause inside a scan
// (lib/useScanner.ts tells a scanner from a person by its pauses).

let keyTime = 0;
const pressedAt = new WeakMap<Event, number>();

function keyClock(this: Event): number {
  if (this.type === "keydown" && !pressedAt.has(this)) pressedAt.set(this, keyTime += 10);
  return pressedAt.get(this) ?? keyTime;
}

/** In a test's `beforeEach`. */
export const startKeyClock = () => {
  vi.spyOn(Event.prototype, "timeStamp", "get").mockImplementation(keyClock);
};

/** The hand goes from the keys to the scanner. */
export const pause = () => { keyTime += 80; };
