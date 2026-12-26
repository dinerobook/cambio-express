// The check scanner, reached through the DineroBook Check Desk Windows
// app (desktop/windows). The app shows this site in a WebView2 window
// and talks to the MagTek Excella on the store PC; the page asks it
// through `window.chrome.webview` messages. In a plain browser there is
// no scanner and the cashier types the MICR line instead.
// The same app holds the computer's own key: `signDevice` has it sign a
// challenge from the server, which is how check cashing knows the
// store's computer.
// Message contract: api/Modules/CheckCashing/INVARIANTS.md ("Scanner",
// "One computer").

/** The Windows app's installer: always the current version
 *  (desktop/windows/README.md). */
export const CHECK_DESK_INSTALLER =
  "https://github.com/dinerobook/cambio-express/releases/download/check-desk/DineroBookCheckDesk-Setup.exe";

/** MagTek's own page with the Excella's Windows driver. */
export const SCANNER_DRIVER_PAGE = "https://www.magtek.com/support/excella-stx?tab=software";

export type ScannerStatus = "ready" | "not_connected";

/** Why the scanner is not ready (the app's ScannerProblems). */
export type ScannerProblem =
  | "looking" | "no_driver" | "bad_driver" | "not_found" | "no_answer";

export interface ScannerInfo {
  ready: boolean;
  problem: ScannerProblem;
  /** "MagTek Excella STX", with what it says about itself. */
  model: string;
  serial: string;
  firmware: string;
}

/** The Windows app itself. */
export interface DesktopAppInfo {
  version: string;
  /** A newer version, downloaded and waiting for a restart. */
  update: string | null;
}

/** Why a scan gave nothing: the app's error codes. */
export type ScanErrorCode =
  | "not_connected" | "no_check" | "jam" | "busy" | "failed" | "no_app";

export interface ScanResult {
  /** The MICR line as the scanner read it. */
  raw: string;
  routing: string;
  account: string;
  number: string;
  /** Cents, when the check carries the amount field. */
  amountCents: number | null;
  /** Base64 JPEG pictures of the check's two sides, when taken. */
  front: string | null;
  back: string | null;
}

export class ScanError extends Error {
  readonly code: ScanErrorCode;
  constructor(code: ScanErrorCode, message = "") {
    super(message || code);
    this.code = code;
  }
}

interface WebViewBridge {
  postMessage(message: unknown): void;
  addEventListener(type: "message", fn: (e: { data: unknown }) => void): void;
  removeEventListener(type: "message", fn: (e: { data: unknown }) => void): void;
}

function bridge(): WebViewBridge | null {
  const w = window as unknown as { chrome?: { webview?: WebViewBridge } };
  return w.chrome?.webview ?? null;
}

/** True inside the Check Desk Windows app. */
export function inDesktopApp(): boolean {
  return bridge() != null;
}

interface Reply {
  type: "scanner.reply" | "device.reply" | "app.reply";
  id: number;
  ok: boolean;
  public_key?: string;
  signature?: string;
  status?: ScannerStatus;
  problem?: ScannerProblem;
  model?: string;
  serial?: string;
  firmware?: string;
  version?: string;
  update?: string | null;
  error?: ScanErrorCode;
  message?: string;
  micr?: {
    raw?: string; routing?: string; account?: string; number?: string;
    amount_cents?: number | null;
  };
  front?: string | null;
  back?: string | null;
}

let nextId = 1;

/** Send one request to the app and wait for its reply. */
function ask(
  type:
    | "scanner.status" | "scanner.info" | "scanner.scan" | "device.sign"
    | "app.info" | "app.restart",
  timeoutMs: number,
  extra: Record<string, string> = {},
): Promise<Reply> {
  const wv = bridge();
  if (!wv) return Promise.reject(new ScanError("no_app"));
  const id = nextId++;
  return new Promise<Reply>((resolve, reject) => {
    const timer = window.setTimeout(() => {
      wv.removeEventListener("message", onMessage);
      reject(new ScanError("no_check"));
    }, timeoutMs);
    function onMessage(e: { data: unknown }) {
      const reply = e.data as Reply | null;
      if (!reply || reply.type !== `${type.split(".")[0]}.reply` || reply.id !== id) return;
      window.clearTimeout(timer);
      wv?.removeEventListener("message", onMessage);
      resolve(reply);
    }
    wv.addEventListener("message", onMessage);
    wv.postMessage({ type, id, ...extra });
  });
}

/** Whether the app sees the scanner. */
export async function scannerStatus(): Promise<ScannerStatus> {
  if (!bridge()) return "not_connected";
  try {
    // The app answers within 4 seconds, also when the scanner does not.
    const reply = await ask("scanner.status", 8_000);
    return reply.ok && reply.status === "ready" ? "ready" : "not_connected";
  } catch {
    return "not_connected";
  }
}

/** Which scanner the app sees, or why none; null when the app is too
 *  old to say (before 1.1.0). */
export async function scannerInfo(): Promise<ScannerInfo | null> {
  try {
    const reply = await ask("scanner.info", 8_000);
    return {
      ready: reply.status === "ready",
      problem: reply.problem || "not_found",
      model: reply.model ?? "",
      serial: reply.serial ?? "",
      firmware: reply.firmware ?? "",
    };
  } catch {
    return null;
  }
}

/** The app's version; null when it is too old to say (before 1.1.0). */
export async function desktopAppInfo(): Promise<DesktopAppInfo | null> {
  try {
    const reply = await ask("app.info", 3_000);
    return { version: reply.version ?? "", update: reply.update ?? null };
  } catch {
    return null;
  }
}

/** Close the app, put the waiting version in and open it again. False
 *  when it could not. */
export async function restartDesktopApp(): Promise<boolean> {
  try {
    return (await ask("app.restart", 10_000)).ok;
  } catch {
    return false;
  }
}

/** Get the scanner ready and wait for a check (the app gives up after a
 *  minute with ``no_check``). */
export async function scanCheck(): Promise<ScanResult> {
  const reply = await ask("scanner.scan", 90_000);
  if (!reply.ok) throw new ScanError(reply.error ?? "failed", reply.message);
  const m = reply.micr ?? {};
  return {
    raw: m.raw ?? "",
    routing: m.routing ?? "",
    account: m.account ?? "",
    number: m.number ?? "",
    amountCents: m.amount_cents ?? null,
    front: reply.front ?? null,
    back: reply.back ?? null,
  };
}

/** This computer's key signing the server's challenge; null without
 *  the app, or when the computer has no key. */
export async function signDevice(
  challenge: string,
): Promise<{ public_key: string; signature: string } | null> {
  try {
    // Making the key the first time can take the security chip a while.
    const reply = await ask("device.sign", 20_000, { challenge });
    return reply.ok && reply.public_key && reply.signature
      ? { public_key: reply.public_key, signature: reply.signature }
      : null;
  } catch {
    return null;
  }
}

/** Tell the app to stop waiting for a check. */
export function cancelScan(): void {
  bridge()?.postMessage({ type: "scanner.cancel" });
}
