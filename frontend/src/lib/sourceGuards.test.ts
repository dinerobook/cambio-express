import { describe, expect, it } from "vitest";

// Source ratchets for patterns UI-STANDARDS bans and that kept
// coming back as hand-rolled copies. Each one has a shared helper;
// a new copy fails here and names the helper to use instead.

const sources = import.meta.glob(
  ["../**/*.{ts,tsx}", "!../**/*.test.{ts,tsx}", "!../**/*.d.ts"],
  { query: "?raw", import: "default", eager: true },
) as Record<string, string>;

function offenders(pattern: RegExp, allow: string[] = []): string[] {
  return Object.entries(sources)
    .filter(([path]) => !allow.some((a) => path.endsWith(a)))
    .filter(([, src]) => pattern.test(src))
    .map(([path]) => path);
}

describe("source guards", () => {
  it("finds the source tree", () => {
    expect(Object.keys(sources).length).toBeGreaterThan(100);
  });

  it("guards unsaved edits through the one shared guard", () => {
    // UI-STANDARDS §2 "Unsaved changes": useUnsavedGuard owns the
    // browser prompt, <FormActions guard> the pill and the leave
    // dialog, UnsavedChangesHost the router blocker.
    expect(
      offenders(/["']beforeunload["']/, ["/useUnsavedGuard.ts"]),
    ).toEqual([]);
    expect(
      offenders(/>\s*Unsaved (changes|edits)/i, ["/FormActions.tsx"]),
    ).toEqual([]);
    expect(offenders(/\buseBlocker\(/, ["/UnsavedChangesHost.tsx"])).toEqual([]);
  });

  it("builds CSV files and saves downloads in one place each", () => {
    // UI-STANDARDS §7 "Export": a list's CSV is the kit DataTable's
    // `exportCsv` (lib/csv.ts writes the file: plain-number money,
    // store-time dates, formulas defused, BOM). A page that glues
    // its own `text/csv` Blob or anchor download skips all of that.
    expect(offenders(/text\/csv/, ["./csv.ts", "/lib/csv.ts"])).toEqual([]);
    // CheckPictures shows a fetched picture on screen (no download).
    expect(offenders(/URL\.createObjectURL\(/, [
      "./api.ts", "/lib/api.ts", "/components/CheckPictures.tsx",
    ])).toEqual([]);
  });

  it("writes CSV money and days through csvMoney / csvDate", () => {
    // A raw number cell writes 1234.5 instead of 1234.50, and a raw
    // day skips the store clock (check cashing's Checks and Bad
    // checks did both). Money columns go through csvMoney, dates
    // through csvDate / csvTimestamp.
    expect(
      offenders(/csv: \(\w+\) => \(?[\w ?.=">]*\b\w+\.\w*(amount|balance|fee|cash|total|owed|price|cost)\b(?!_)\s*[,):]/),
    ).toEqual([]);
    expect(
      offenders(/csv: \(\w+\) => \w+\.\w*(_on|_day|_date)\s*[,}]/),
    ).toEqual([]);
  });

  it("never prints a stored day as raw YYYY-MM-DD", () => {
    // The ACH batch list and the transfers list showed "2026-11-14"
    // while every other list says "Nov 14, 2026": a day goes
    // through formatDate (or formatDateCompact in a dense report).
    expect(offenders(/\{\w+\.\w*(_date|_on|_day)\}\s*(<|·)/)).toEqual([]);
  });

  it("shows a register time on the register's own clock", () => {
    // A sale's time and a day close's period come as the register
    // wrote them, not in UTC: without REGISTER_CLOCK they show five or
    // six hours early (owner, 2026-12-29).
    const call = "(formatTimestamp|formatDateTime|formatDayLabel|formatTime|csvTimestamp)";
    const plain = new RegExp(`${call}\\((?!(?:[^()]|\\([^()]*\\))*REGISTER_CLOCK)`);
    const sales = Object.entries(sources).filter(([path, src]) =>
      /from "[./]+api\/posimport"/.test(src)
      // When a store computer was last seen is a real moment.
      && !path.endsWith("/RegisterComputers.tsx"));
    expect(sales.length).toBeGreaterThan(4);
    expect(sales.filter(([, src]) => plain.test(src)).map(([path]) => path)).toEqual([]);
    // Wherever one of these fields is drawn, whatever the file imports.
    const field = "\\.(started_at|ended_at|receipt_at|sold_at|period_start|period_end)";
    expect(offenders(new RegExp(
      `\\b(format(?!Relative)\\w+|csv(Date|Timestamp))\\([\\w.]+${field}\\)`,
    ))).toEqual([]);
  });

  it("never derives a calendar day from the UTC clock", () => {
    // `toISOString().slice(0, 10)` names the UTC day: tomorrow for a
    // US store after ~7pm. Use todayIso / toIsoDate / daysAgoIso.
    expect(
      offenders(/toISOString\(\)\s*\.(slice\(0,\s*10\)|split\("T"\))/,
        ["/datetime.ts"]),
    ).toEqual([]);
  });

  it("keeps one copy of the local-day helpers", () => {
    expect(offenders(/toLocaleDateString\("en-CA"\)/)).toEqual([]);
    expect(
      offenders(/function\s+(todayIso|localToday|_?isoDate|_?daysAgo)\s*\(/,
        ["/datetime.ts"]),
    ).toEqual([]);
  });

  it("renders dates and times through lib/datetime", () => {
    // `toLocaleDateString()` / `toLocaleTimeString()` render on the
    // DEVICE's clock, and `new Date(apiString)` reads the server's
    // offset-less UTC timestamps as local time (a 10:00 lock in
    // Chicago showed 3:00 PM). Use formatDate / formatDateTime /
    // formatTime / formatTimestamp, and parseTimestamp to compare.
    expect(
      offenders(/toLocale(Date|Time)String\(/, ["/datetime.ts"]),
    ).toEqual([]);
    expect(
      offenders(/new Date\([\w.?]*(_at|At|iso)\)/, ["/datetime.ts"]),
    ).toEqual([]);
    expect(
      offenders(/_at\??\.(slice\(0,\s*1[069]\)|replace\("T")/),
    ).toEqual([]);
  });

  it("reads datetime-local inputs on the store clock", () => {
    // `new Date(inputValue).toISOString()` reads the field on the
    // device's clock; zonedInputToUtcIso reads it on the store's.
    expect(
      offenders(/new Date\((clock\w*|schedule\w*|\w*Local)\)\.toISOString/),
    ).toEqual([]);
  });

  it("keeps one copy of the month names", () => {
    expect(offenders(/"January",\s*"February"/, ["/datetime.ts"])).toEqual([]);
    expect(offenders(/"Jan",\s*"Feb"/, ["/datetime.ts"])).toEqual([]);
  });

  it("formats money through fmtMoney / fmtMoney2", () => {
    // `$${n.toLocaleString()}` / `$${n.toFixed(2)}` are private
    // clones of the formatters (UI-STANDARDS §4). A 4-decimal unit
    // cost (toFixed(4)) is a deliberate exception.
    expect(
      offenders(/\$\$\{[^}]*(toLocaleString\(|toFixed\([0-2]\))/,
        ["/formatters.ts"]),
    ).toEqual([]);
  });

  it("uses DateInput, never a raw date input", () => {
    expect(offenders(/type="date"/, ["/DateInput.tsx"])).toEqual([]);
  });

  it("turns caught errors into text through apiErrorMessage", () => {
    // `err instanceof Error ? err.message : "…"` (and the
    // `if (e instanceof Error) return e.message` helper spelling) is
    // what apiErrorMessage(err, "…") does — pass `{ anyError: true }`
    // when a browser API or our own code throws a sentence meant for
    // the person.
    expect(
      offenders(/instanceof Error\s*\?\s*(`[^`]*)?[\w.]+\.message/,
        ["/lib/api.ts"]),
    ).toEqual([]);
    expect(
      offenders(/instanceof Error\)\s*return\s+\w+\.message/,
        ["/lib/api.ts"]),
    ).toEqual([]);
    // Same for an ApiError: `err instanceof ApiError ? err.message : "…"`.
    expect(
      offenders(/instanceof ApiError\s*\?\s*[\w.]+\.message/,
        ["/lib/api.ts", "/useApiErrorToast.ts"]),
    ).toEqual([]);
  });

  it("toasts API errors through useApiErrorToast", () => {
    // toast({ message: apiErrorMessage(err, "…"), tone: "error" }) is
    // what useApiErrorToast()(err, "…") does.
    expect(
      offenders(
        /toast\(\{\s*message:\s*apiErrorMessage\(\w+,\s*"[^"]*"\),\s*tone:\s*"error",?\s*\}\)/,
        ["/useApiErrorToast.ts"],
      ),
    ).toEqual([]);
  });

  it("keeps one money transfer form", () => {
    // UI-STANDARDS §6: New transfer and Edit transfer both render
    // components/TransferForm.tsx (they were two hand-kept copies that
    // drifted). Its schema and starting values live in lib/transferForm.ts.
    expect(offenders(/<SenderAutocomplete\b/, ["/components/TransferForm.tsx"])).toEqual([]);
    expect(offenders(/sender_name: z\./, ["transferForm.ts"])).toEqual([]);
  });

  it("keeps one copy of the public-page chrome pieces", () => {
    // main.tsx registers the service worker on every boot
    // (lib/installPrompt.ts); a page-level copy is dead code.
    expect(
      offenders(/serviceWorker\.register\(/,
        ["installPrompt.ts", "/push.ts"]),
    ).toEqual([]);
    // The brand mark + name is <BrandLink />.
    expect(offenders(/brand-mark\.svg/, ["/components/BrandLink.tsx"]))
      .toEqual([]);
  });

  it("never ships an inline <style> element", () => {
    // Styles live in ui.css or a co-located *.module.css, where the
    // token guard (tests/test_theme_tokens.py) can see them; Privacy
    // carried a whole copy of the sign-in chrome this way.
    expect(offenders(/<style(>\{|\s+[a-z])/)).toEqual([]);
  });
});
