// Pretend to be the DineroBook Check Desk Windows app: `answer` replies
// to each message the page posts (lib/scanner.ts). Returns what the page
// sent; call `leaveDeskApp` in afterEach.

export type DeskMsg = { type: string; id?: number; challenge?: string };

export function fakeDeskApp(
  answer: (msg: DeskMsg) => Record<string, unknown> | null = () => null,
): DeskMsg[] {
  const listeners = new Set<(e: { data: unknown }) => void>();
  const sent: DeskMsg[] = [];
  (window as unknown as { chrome: unknown }).chrome = {
    webview: {
      postMessage(msg: DeskMsg) {
        sent.push(msg);
        const reply = answer(msg);
        if (reply) {
          window.setTimeout(() => listeners.forEach((fn) => fn({
            data: { type: `${msg.type.split(".")[0]}.reply`, id: msg.id, ...reply },
          })), 0);
        }
      },
      addEventListener: (_: string, fn: (e: { data: unknown }) => void) => listeners.add(fn),
      removeEventListener: (_: string, fn: (e: { data: unknown }) => void) => listeners.delete(fn),
    },
  };
  return sent;
}

export function leaveDeskApp(): void {
  delete (window as unknown as { chrome?: unknown }).chrome;
}
