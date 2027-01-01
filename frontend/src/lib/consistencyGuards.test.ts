import { describe, expect, it } from "vitest";

import { en } from "../i18n/en";
import { es } from "../i18n/es";
import { CHECK_NAV, NAV } from "../components/navConfig";
import { RESOURCE_LABELS } from "../components/PermissionMatrixTable";
import matrixCss from "../components/PermissionMatrixTable.module.css?raw";
import shellCss from "../styles.css?raw";
import shellSrc from "../components/AppShell.tsx?raw";

// Ratchets for the cross-page standards set by the 2026-10-21
// consistency sweep (UI-STANDARDS §2, §7b, §10). Each failure names
// the file and the rule; the fix is in the standard, not here.

const sources = import.meta.glob(
  ["../**/*.{ts,tsx}", "!../**/*.test.{ts,tsx}", "!../**/*.d.ts"],
  { query: "?raw", import: "default", eager: true },
) as Record<string, string>;

const appSource = sources["../App.tsx"];

// Words that keep their capital inside a sentence-case label:
// acronyms, product and company names.
const PROPER = new Set([
  "MSB", "ACH", "P&L", "TV", "Fire", "DineroBook", "Intermex", "Maxi",
  "Barri", "US", "Stripe", "CSV", "PDF", "JSON", "ID", "2FA", "SMS", "EBT",
  "POS", "MRR", "ARR", "I",
]);

/** The words of `label` that break sentence case. */
function titleCased(label: string): string[] {
  return label
    .split(/\s+/)
    // the first WORD keeps its capital ("+ New batch", "% Change")
    .slice(label.split(/\s+/).findIndex((w) => /[A-Za-z]/.test(w)) + 1)
    .map((w) => w.replace(/^[("'“]+|[)"'”.,:!?]+$/g, ""))
    .filter((w) => /^[A-Z][a-z]/.test(w) && !PROPER.has(w));
}

function offending(pattern: RegExp, files: [string, string][]): string[] {
  const out: string[] = [];
  for (const [path, src] of files) {
    for (const m of src.matchAll(pattern)) {
      if (titleCased(m[1]).length) out.push(`${path}: "${m[1]}"`);
    }
  }
  return out;
}

const routeFiles = Object.entries(sources).filter(([p]) =>
  p.startsWith("../routes/") || p.startsWith("../components/"));

describe("sentence case", () => {
  it("names every sidebar section and item in sentence case", () => {
    const bad = [...NAV, ...CHECK_NAV].flatMap((g) => [g.title, ...g.items.map((i) => i.label)])
      .filter((l) => titleCased(l).length);
    expect(bad).toEqual([]);
  });

  it("titles every page in sentence case", () => {
    expect(
      offending(/<PageHeader[^>]*?\btitle=\{?"([^"]+)"/gs, routeFiles),
    ).toEqual([]);
  });

  it("labels report titles, KPIs and columns in sentence case", () => {
    const reports = routeFiles.filter(([p]) => p.includes("/routes/reports/"));
    expect(offending(/\b(?:title|label)[=:]\s*"([^"]+)"/g, reports)).toEqual([]);
  });

  it("labels fields, buttons and table headers in sentence case", () => {
    expect(
      offending(/<Field\s[^>]*?\blabel="([^"]+)"/gs, routeFiles),
    ).toEqual([]);
    expect(offending(/\bheader:\s*"([^"]+)"/g, routeFiles)).toEqual([]);
    expect(
      offending(/<(?:Button|ButtonLink)\b[^>]*>\s*([A-Z+][^<{]*?)\s*<\//g, routeFiles),
    ).toEqual([]);
    // the same for a label picked by a ternary: {busy ? "Saving…" : "Save changes"}
    const picked: string[] = [];
    for (const [path, src] of routeFiles) {
      for (const m of src.matchAll(/<(?:Button|ButtonLink)\b[^>]*>\s*\{([^{}]*(?:\([^{}]*\))?[^{}]*)\}\s*<\//g)) {
        for (const lit of m[1].matchAll(/"([^"]+)"/g)) {
          if (titleCased(lit[1]).length) picked.push(`${path}: "${lit[1]}"`);
        }
      }
    }
    expect(picked).toEqual([]);
  });

  it("titles the dashboards in sentence case", () => {
    expect(offending(/(?:\?|:)\s*"([A-Z][a-z]+ [A-Za-z]+)"\s*(?::|;)/g,
      routeFiles.filter(([p]) => p.endsWith("/Dashboard.tsx")))).toEqual([]);
  });
});

describe("one name per page", () => {
  // Every sidebar item opens a page whose title IS the item's label.
  const lazyImports = new Map<string, string>();
  for (const m of appSource.matchAll(/const (\w+) = lazy\(\s*\(\) => import\("\.\/([^"]+)"\),?\s*\)/g)) {
    lazyImports.set(m[1], m[2]);
  }
  for (const m of appSource.matchAll(/import (\w+) from "\.\/([^"]+)";/g)) {
    lazyImports.set(m[1], m[2]);
  }
  const routeComponent = new Map<string, string>();
  for (const m of appSource.matchAll(/path="([^"]+)"[^>]*element=\{(?:<\w+[^>]*>\s*)*<(\w+)/g)) {
    const path = `/${m[1].replace(/^\//, "")}`;
    if (!routeComponent.has(path)) routeComponent.set(path, m[2]);
  }

  const cases = NAV.flatMap((g) => g.items).map((item) => {
    const path = item.to.split("?")[0];
    // A tab of a layout route (/settings/profile) is that layout's page.
    const comp = routeComponent.get(path) ?? routeComponent.get(`/${path.split("/")[1]}`);
    const file = comp ? lazyImports.get(comp) : undefined;
    const src = file ? sources[`../${file}.tsx`] : undefined;
    const titles = src
      ? [...src.matchAll(/<PageHeader[^>]*?\btitle=\{?"([^"]+)"/gs)].map((t) => t[1])
      : [];
    const centre = src?.match(/<ReportCenter\b[^>]*?title=\{"([^"]+)"\}/)?.[1];
    return { item: item.label, path, titles: centre ? [centre] : titles, src };
  });

  it("resolves every sidebar item to its page", () => {
    expect(cases.filter((c) => !c.src).map((c) => c.path)).toEqual([]);
  });

  it.each(cases.filter((c) => c.titles.length))(
    "$path is titled \"$item\" like its sidebar link",
    ({ item, titles }) => {
      for (const t of titles) expect(t).toBe(item);
    },
  );
});

describe("a register transaction is a transaction", () => {
  // Owner, 2026-12-16 and 2026-12-26. "Ticket" is only a request to Support.
  const SUPPORT = /^(saTix|ticket|support|notify\.ticket|audit\.(saTicket|targetTicket)|perm\.(sa_ticket|resSupport)|status\.serverFailed)/;

  it.each([["English", en], ["Spanish", es]])("never says ticket for one (%s)", (_name, words) => {
    const wrong = Object.entries(words)
      .filter(([key, value]) => !SUPPORT.test(key) && /ticket/i.test(value.replace(/\{\w+\}/g, "")))
      .map(([key, value]) => `${key}: ${value}`);
    expect(wrong).toEqual([]);
  });
});

describe("page trail", () => {
  it("builds every trail from the sidebar through PageCrumbs", () => {
    const hand = routeFiles
      .filter(([p]) => !p.endsWith("/PageCrumbs.tsx") && !p.includes("/components/ui/"))
      .filter(([, src]) => /<Breadcrumbs\b/.test(src))
      .map(([p]) => p);
    expect(hand).toEqual([]);
  });

  it("puts the trail on every page that has a page header", () => {
    // Dashboards are where you land, hubs are the sections themselves,
    // and sign-in pages have no sidebar.
    const exempt = [
      "/Dashboard.tsx", "/SectionHub.tsx", "/ReportCenter.tsx",
      "/CashCheck.tsx",
      "/Subscribe.tsx", "/SubscribeSuccess.tsx",
    ];
    const missing = routeFiles
      .filter(([p]) => !p.includes("/components/ui/"))
      .filter(([p]) => !exempt.some((e) => p.endsWith(e)))
      .filter(([, src]) => /<PageHeader\b/.test(src) && !/<PageCrumbs\b/.test(src))
      .map(([p]) => p);
    expect(missing).toEqual([]);
  });
});

describe("popups and forms", () => {
  const dialogs = routeFiles.flatMap(([path, src]) =>
    [...src.matchAll(/<ConfirmDialog\b[\s\S]*?\n\s*\/>/g)].map((m) => ({ path, block: m[0] })),
  );

  it("finds the confirm popups", () => {
    expect(dialogs.length).toBeGreaterThan(30);
  });

  it("colours every destructive confirm button red", () => {
    const bad = dialogs
      .filter((d) => /confirmLabel=\{?"(Delete|Remove|Disconnect|Revoke|Deactivate|Unlink|Unpair)/.test(d.block))
      .filter((d) => !/confirmTone="danger"/.test(d.block))
      .map((d) => d.path);
    expect(bad).toEqual([]);
  });

  it("asks a destructive confirm as a question", () => {
    const bad = dialogs
      .map((d) => ({ ...d, title: d.block.match(/title=(?:"([^"]+)"|\{`([^`]+)`\})/)?.slice(1).find(Boolean) }))
      .filter((d) => d.title && /^(Delete|Remove|Disconnect|Revoke|Deactivate|Unlink|Unpair|Lock)\b/.test(d.title))
      .filter((d) => !d.title!.trim().endsWith("?"))
      .map((d) => `${d.path}: ${d.title}`);
    expect(bad).toEqual([]);
  });

  it("builds every popup button row from ModalActions", () => {
    // `.modalActions` CSS copies and inline right-aligned flex rows were
    // 14 hand-made versions of the kit's row.
    expect(
      routeFiles
        .filter(([, src]) => /styles\.modalActions|justifyContent: "flex-end", gap: "0\.5rem"/.test(src))
        .map(([p]) => p),
    ).toEqual([]);
  });

  it("opens in-app pages with the router, not a full page load", () => {
    // `href="/transfers"` reloads the whole app (and drops its cache);
    // `to="/transfers"` is a router link.
    expect(
      routeFiles
        .filter(([, src]) => /<(ButtonLink|AppLink)\s[^>]*href=(\{`|")\//.test(src))
        .map(([p]) => p),
    ).toEqual([]);
  });

  it("calls signing out Sign out", () => {
    expect(
      routeFiles.filter(([, src]) => />\s*Log out\s*</.test(src)).map(([p]) => p),
    ).toEqual([]);
  });
});

describe("permission editors", () => {
  it("never hand-writes a role-grid save or reset loop on a page", () => {
    // Three pages once carried their own copy of the load / toggle /
    // save / reset loop, and they had drifted (no reset confirm on
    // one, every role re-sent as an override on another). A role is
    // saved through the roles routes (api/roles.ts, api/superadmin.ts).
    expect(
      routeFiles
        .filter(([, src]) => /\/permissions(\/reset)?["`],\s*\{\s*method/.test(src))
        .map(([p]) => p),
    ).toEqual([]);
  });

  it("names permission areas in sentence case, as the sidebar does", () => {
    expect(Object.values(RESOURCE_LABELS).map((k) => en[k]).filter((l) => titleCased(l).length)).toEqual([]);
    // CSS capitalize turned "Money transfers" back into "Money Transfers".
    expect(matrixCss).not.toMatch(/text-transform:\s*capitalize/);
  });

  it("names roles through roleLabel and RolePill", () => {
    expect(
      routeFiles
        .filter(([p]) => !p.endsWith("/RolePill.tsx"))
        .filter(([, src]) => /\badmin:\s*"Admin"|=== "admin" \? "Admin"|roleTone\(|"Super Admin"|return "(Owner|Admin|Employee)";/.test(src))
        .map(([p]) => p),
    ).toEqual([]);
  });
});

describe("counts", () => {
  it("formats counts through fmtNumber", () => {
    // A bare toLocaleString() picks its own rounding and skips the
    // plural; quantities that can be fractional are the exception.
    const allow = [
      "/formatters.ts", "/ItemMovement.tsx", "/StoreBookMonth.tsx",
      "/TransactionDetail.tsx",
    ];
    expect(
      Object.entries(sources)
        .filter(([p]) => !allow.some((a) => p.endsWith(a)))
        .filter(([, src]) => /\.toLocaleString\(\)/.test(src))
        .map(([p]) => p),
    ).toEqual([]);
  });

  it("never hand-writes a plural", () => {
    expect(
      Object.entries(sources)
        .filter(([, src]) => /=== 1 \? "[a-z]+" : "[a-z]+"/.test(src))
        .map(([p]) => p),
    ).toEqual([]);
  });
});


describe("phone top bar", () => {
  // A 466px-wide top bar (store name + trial chip + icons) widened
  // every page past a 375px phone screen (2026-10-21).
  const phone = shellCss.slice(shellCss.indexOf("@media (max-width: 768px)"));

  it("never lets a child widen the page column", () => {
    expect(phone).toMatch(/grid-template-columns:\s*minmax\(0,\s*1fr\)/);
  });

  it("lets the store name give way instead of the screen", () => {
    expect(phone).toMatch(/\.app-topbar > \* \{ flex-shrink: 0; \}/);
    expect(phone).toMatch(/\.app-topbar > \.app-store-chip \{ flex-shrink: 1; \}/);
    expect(phone).toMatch(/\.app-topbar > \.app-trial-chip \{ flex-shrink: 1; min-width: 0; \}/);
    expect(shellCss).toMatch(/\.app-trial-chip-text \{[^}]*text-overflow: ellipsis/);
    expect(shellCss).toMatch(/\.app-store-chip-label \{[^}]*text-overflow: ellipsis/);
    expect(shellSrc).toContain('<span className="app-store-chip-label">{label}</span>');
  });

  it("keeps the referral badge named when its amount is hidden", () => {
    expect(shellCss).toMatch(/\.app-referral-badge-amount \{\s*display: none;/);
    // Named through the translator (UI-STANDARDS §10).
    expect(shellSrc).toContain('aria-label={t("shell.referralLabel")}');
    expect(en["shell.referralLabel"]).toBe("Referrals: earn $100");
  });
});

describe("nothing overflows its box: pills and tables", () => {
  // Owner, 2026-12-01: on the phone dashboard the "320 bank
  // transactions to reconcile" pill ran out of its tile, and the
  // two-column "By period" table left half its card empty. Both
  // came from shared code, so the guards sit on the shared code.
  // UI-STANDARDS §3 "Pills" and §7 "Tables".
  const css = import.meta.glob(["../**/*.css"], {
    query: "?raw", import: "default", eager: true,
  }) as Record<string, string>;
  const uiCss = css["../components/ui/ui.css"];

  it("draws every pill from one shared box that wraps inside its parent", () => {
    const rule = uiCss.match(/\.ds-pill \{([^}]*)\}/)?.[1] ?? "";
    expect(rule).toMatch(/width: fit-content;/);
    expect(rule).toMatch(/max-width: 100%;/);
    expect(rule).toMatch(/min-width: 0;/);
    // `max-content` made a pill count its whole sentence as its
    // smallest size, so a flex row could not shrink it.
    expect(rule).not.toMatch(/max-content|nowrap/);
    // `anywhere` let a table column shrink to one letter: "info"
    // showed as "inf / o". A word stays whole unless it alone is wider
    // than the box.
    expect(rule).toMatch(/overflow-wrap: break-word;/);
    expect(rule).not.toMatch(/anywhere/);
    expect(sources["../components/ui/Pill.tsx"]).toContain('"ds-pill');
    expect(sources["../components/ui/BreakdownPills.tsx"])
      .toContain('className="ds-pill ds-breakdown__pill"');
  });

  it("never hand-rolls a rounded tag in a page's CSS (use <Pill>)", () => {
    // Fully rounded boxes outside the kit that are NOT a status tag:
    // buttons, a segmented switch, a removable chip, a count circle,
    // dots, and the logged-out chrome (UI-STANDARDS §7a).
    const allowed = new Set([
      "LanguageSwitch.module.css .switch",
      "LanguageSwitch.module.css .option",
      "auth.module.css .statusPill",
      "auth.module.css .pillDot",
      "FuelGrades.module.css .seenCode",
      "RegisterFigure.module.css .use",
      // A step's number or tick, a circle beside its sentence.
      "StoreBookSetupSteps.module.css .mark",
      "SettingsMoneyServices.module.css .countryChip",
      "SupportTickets.module.css .unreadBadge",
    ]);
    const bad: string[] = [];
    for (const [path, src] of Object.entries(css)) {
      if (!path.endsWith(".module.css") || path.includes("/components/ui/")) continue;
      for (const m of src.matchAll(/(\.[\w-]+)[^{}]*\{([^}]*)\}/g)) {
        if (!/border-radius:\s*(999|9999)px/.test(m[2])) continue;
        const key = `${path.split("/").pop()} ${m[1]}`;
        if (!allowed.has(key)) bad.push(key);
      }
    }
    expect(bad).toEqual([]);
  });

  it("never turns tables into blocks app-wide", () => {
    // `table { display: block }` on phones made a table's rows shrink
    // to their content: the table no longer filled its card.
    const bad = Object.entries(css)
      .filter(([p]) => !p.endsWith(".module.css"))
      .filter(([, src]) => /(^|[\s,}])table\s*\{[^}]*display:\s*block/m.test(src))
      .map(([p]) => p);
    expect(bad).toEqual([]);
  });

  it("keeps the shared table scroller and the kit table on it", () => {
    expect(uiCss).toMatch(/\.ds-table-scroll \{[^}]*overflow-x: auto;/);
    expect(sources["../components/ui/Table.tsx"]).toContain("ds-table-scroll");
  });

  it("puts every hand-built <table> in the shared scroller", () => {
    const bad: string[] = [];
    for (const [path, src] of Object.entries(sources)) {
      if (path === "../components/ui/Table.tsx") continue;
      for (const m of src.matchAll(/<table\b/g)) {
        const before = src.slice(0, m.index);
        const opener = before.slice(before.lastIndexOf("<div"));
        if (!/^<div className="ds-table-scroll">/.test(opener)) {
          bad.push(`${path}:${before.split("\n").length}`);
        }
      }
    }
    expect(bad).toEqual([]);
  });

  it("caps every auto-fit grid's column at the width it has", () => {
    // `repeat(auto-fit, minmax(360px, 1fr))` on a 360px phone made
    // the dashboard's Recent transfers card wider than the screen.
    // `minmax(min(360px, 100%), 1fr)` keeps one column that fits.
    const re = /repeat\((?:auto-fit|auto-fill),\s*minmax\((?!min\()/;
    const bad = [...Object.entries(css), ...Object.entries(sources)]
      .filter(([, src]) => re.test(src))
      .map(([p]) => p);
    expect(bad).toEqual([]);
  });

  it("keeps a popup inside the room Radix measured for it", () => {
    // Its padding on top of that room pushed the date popup 17px off
    // a phone's screen, the days and Apply with it (2026-12-27).
    const capped = Object.entries(css).flatMap(([path, src]) => (
      (src.match(/[^{}]*\{[^{}]*radix-popover-content-available[^{}]*\}/g) ?? [])
        .map((rule) => ({ path, rule }))));
    expect(capped.length).toBeGreaterThanOrEqual(3);
    // Every box counts its padding in its width (styles.css), so no
    // rule goes back to the browser's own way.
    expect(Object.entries(css).find(([path]) => path.endsWith("/styles.css"))?.[1])
      .toMatch(/\*, \*::before, \*::after \{\s*box-sizing: border-box;/);
    expect(Object.entries(css).filter(([, src]) => src.includes("box-sizing: content-box"))
      .map(([path]) => path)).toEqual([]);
  });

  it("titles cards with the kit SectionTitle, never a page's own <h2> class", () => {
    // Eleven pages styled their own card heading (four font sizes,
    // two in capitals) until 2026-12-01. Left: the logged-out pages
    // (own chrome, UI-STANDARDS §7a), the printed receipt, a plan
    // tile's name, the daily book's panel label and the bell popover.
    const allowed = new Set([
      "../components/SiteSections.tsx", "../components/HomeSections.tsx", "../routes/Login.tsx", "../routes/TwoFactor.tsx",
      "../routes/TransferReceipt.tsx", "../routes/Subscribe.tsx",
      "../routes/EditDailyBook.tsx", "../components/NotificationBell.tsx",
      "../components/ui/Modal.tsx",
    ]);
    const bad = Object.entries(sources)
      .filter(([p, src]) => !allowed.has(p) && /<h2 className=\{styles\./.test(src))
      .map(([p]) => p);
    expect(bad).toEqual([]);
  });

  it("sets mono and muted text with ds-mono / ds-muted, never a page's one-line class", () => {
    const bad: string[] = [];
    const oneLiners = [
      /(\.[\w-]+)\s*\{\s*font-family:\s*var\(--db-font-mono\);\s*\}/g,
      /(\.[\w-]+)\s*\{\s*color:\s*var\(--db-text-muted\);\s*\}/g,
    ];
    for (const [path, src] of Object.entries(css)) {
      if (!path.endsWith(".module.css")) continue;
      for (const re of oneLiners) {
        for (const m of src.matchAll(re)) {
          // A class other rules also style (`.stat dd.num`) is more
          // than a font or a colour, so it may stay.
          const uses = src.split(new RegExp(`\\${m[1]}\\b`)).length - 1;
          const composed = new RegExp(`composes:[^;]*\\b${m[1].slice(1)}\\b`).test(src);
          if (uses === 1 && !composed) bad.push(`${path} ${m[1]}`);
        }
      }
    }
    expect(bad).toEqual([]);
  });

  it("never wraps the kit <Table> in a second scroller", () => {
    const bad: string[] = [];
    for (const [path, src] of Object.entries(sources)) {
      for (const m of src.matchAll(/<div[^>]*>\s*<Table\b/g)) {
        if (/overflowX|overflow-x|tableWrap|tableScroll|ds-table-scroll/i.test(m[0])) {
          bad.push(`${path}: ${m[0].split("\n")[0]}`);
        }
      }
    }
    expect(bad).toEqual([]);
  });
});

// ── Add opens a popup (UI-STANDARDS "Popup or page") ─────────────
//
// Owner, 2026-12-04: clicking Add opens a popup on the page you are
// on, never a page of its own. Only these forms keep a /new page, each
// for the reason UI-STANDARDS names (line items, running money entry,
// a whole permission grid, or a desk-app screen). An old /new address
// whose form became a popup is a redirect (<Navigate…>), which this
// check skips. A new short Add form gets a popup, not a line here.
const PAGE_KEPT_ADD_FORMS = new Set([
  "transfers/new",                 // money entry: the transfer form
  "batches/new",                   // an ACH batch picks its transfers
  "purchase-invoices/new",         // line items
  "return-checks/batches/new",     // one row per check the bank sent back
  "check-cashing/customers/new",   // desk app (DeskPage)
  "check-cashing/companies/new",   // desk app (DeskPage)
]);

describe("Add opens a popup, not a page", () => {
  it("every /new page route is one of the page-kept forms", () => {
    const pages: string[] = [];
    for (const line of appSource.split("\n")) {
      const m = line.match(/<Route path="([^"]*\/new|new)"/);
      if (!m) continue;
      // A redirect (an old address that now opens a popup) is fine.
      if (/element=\{<Navigate/.test(line)) continue;
      pages.push(m[1]);
    }
    expect(pages.length).toBeGreaterThan(0);
    expect(pages.filter((p) => !PAGE_KEPT_ADD_FORMS.has(p))).toEqual([]);
  });
});

describe("filters are built into the table", () => {
  // UI-STANDARDS §7, the check cashing desk's lists too.
  it("only the kit's row types into a list's search", () => {
    const own = Object.entries(sources)
      .filter(([path, src]) => !["../components/ui/FilterBar.tsx", "./useUrlFilterState.ts"].includes(path)
        && /\.debounced\("/.test(src))
      .map(([path]) => path);
    expect(own).toEqual([]);
  });
});

describe("one password box", () => {
  it("draws every password field with the kit PasswordInput (show / hide)", () => {
    // Owner, 2026-12-09 (PaceUI study): every password can be shown
    // before it is saved. The check-cashing TIN box is a masked ID,
    // not a password, and keeps its own input.
    const allowed = new Set([
      "../components/ui/PasswordInput.tsx",
      "../components/CtrDetails.tsx",
    ]);
    const bad = Object.entries(sources)
      .filter(([f, src]) => !allowed.has(f) && /type="password"/.test(src))
      .map(([f]) => f);
    expect(bad).toEqual([]);
  });
});

describe("one open/close pattern", () => {
  // Owner, 2026-12-13: every part of the app that opens and closes
  // must look and work alike. The caret leads, on the left (owner's
  // pick), pointing right when closed and down when open. A card is
  // the kit <Accordion>, a short section the kit <Disclosure>, a
  // table row <DataTable expandable>. UI-STANDARDS §5 "Open and close".
  const kit = new Set([
    "../components/ui/Accordion.tsx",
    "../components/ui/Caret.tsx",
  ]);

  it("builds no <details> / <summary> outside the kit", () => {
    const bad = routeFiles
      .filter(([p, src]) => !kit.has(p) && /<(details|summary)[\s>]/.test(src))
      .map(([p]) => p);
    expect(bad).toEqual([]);
  });

  it("draws the caret only in the kit <Caret>", () => {
    const bad = routeFiles
      .filter(([p, src]) => p !== "../components/ui/Caret.tsx" && src.includes("9 18 15 12 9 6"))
      .map(([p]) => p);
    expect(bad).toEqual([]);
  });

  it("opens table rows only through DataTable expandable", () => {
    const bad = routeFiles
      .filter(([, src]) => /expandedRow=/.test(src))
      .map(([p]) => p);
    expect(bad).toEqual([]);
  });
});

describe("explanations go behind the (i)", () => {
  // Owner, 2026-12-23: long texts made every screen heavy. How a thing
  // works, where a number comes from and why a box is there go in the
  // kit `tip` (PageHeader, Section, Field, TabsBar) or <InfoTip>; the
  // page keeps errors, warnings and one short sentence. UI-STANDARDS
  // §1 "Explanations go behind the (i)".
  const LONG = 90;
  // Screens not swept yet. This list only gets shorter.
  const LATER = new Set<string>([
    "cats.subtitle",
    "daily.expensesCashNote",
    "daily.expensesCheckNote",
    "daily.payrollCheckNote",
    "daily.purchasesCashNote",
    "daily.purchasesCheckNote",
    "starter.storeHelp",
    "transfer.paidByCardHint",
  ]);
  // Read before a person acts, or the only thing on the screen: a
  // warning, a consequence of saving, a state with its next step.
  const KEEP = new Set<string>([
    "adminSub.cancelLead",
    "bank.connectBody",
    "bankTxn.lockedLine",
    "checkCashing.badWriteOffMessage",
    "checkCashing.desktopOnly",
    "checkCashing.needsApp",
    "checkCashing.reportBadMessage",
    "coa.applies",
    "customer.mergeLead",
    "daily.noMoneyOrderCompanies",
    "devices.noCamera",
    "forgot.subtitle",
    "fuel.noRegister",
    "fuel.pay.noCardsBody",
    "intermex.lead",
    "invForm.countedBody",
    "match.beforeLead",
    "money.bankChangeMessage",
    "notify.pushNotConfigured",
    "notify.pushUnsupported",
    "paystub.footer",
    "referral.unlockLead",
    "reset.missingHint",
    "saMaint.confirmOnBody",
    "sbDay.reg.shifts",
    "sbDay.reg.taxSplit",
    "sbDay.reg.twoCloses",
    "signup.referral",
    "subOk.pendingLead",
    "tfa.saveSub",
    "tfa.setupSub",
    "tv.regenCopy",
  ]);
  const text = en as Record<string, string>;
  const found = routeFiles.flatMap(([, src]) => [
    ...src.matchAll(/(?:\w*[hH]int|subtitle|\w*[nN]ote)=\{t\(\s*"([^"]+)"/g),
    ...src.matchAll(/<(?:p|span|div|li|Alert tone="info")\b[^>]*>\s*\{\s*(?:t|tNodes)\(\s*"([^"]+)"/g),
  ].map((m) => m[1])
    // The public home page sells: its words are the page (`site.*`).
    .filter((k) => !k.startsWith("site.") && (text[k] ?? "").length > LONG));

  it("puts no new long text straight on a page", () => {
    expect([...new Set(found)].filter((k) => !LATER.has(k) && !KEEP.has(k))).toEqual([]);
  });

  it("drops a swept text from the lists above", () => {
    expect([...LATER, ...KEEP].filter((k) => !found.includes(k))).toEqual([]);
  });
});

// The second round of the 2026-12-31 sweep (owner: "We need consistency
// across the software so nothing feels off"). UI-STANDARDS §7, §7b.
describe("one look for the same thing", () => {
  /** Every opening tag of `name` in `src`, its attributes whole. */
  function tags(src: string, name: string): string[] {
    const out: string[] = [];
    for (const m of src.matchAll(new RegExp(`<${name}\\b`, "g"))) {
      let depth = 0;
      let i = m.index + m[0].length;
      for (; i < src.length; i += 1) {
        if (src[i] === "{") depth += 1;
        else if (src[i] === "}") depth -= 1;
        else if (src[i] === ">" && depth === 0 && src[i - 1] !== "=") break;
      }
      out.push(src.slice(m.index, i));
    }
    return out;
  }
  // The counter's own pickers: a scan gun and a cashier type into them.
  const isCounterPicker = (p: string) => /\/(CashCheck|CheckPartyPicker)\.tsx$/.test(p);

  it("gives the buttons beside a page title one size", () => {
    expect(routeFiles.filter(([, src]) =>
      tags(src, "PageHeader").some((h) => h.includes('size="sm"'))).map(([p]) => p)).toEqual([]);
  });

  it("starts every add button beside a page title with a plus", () => {
    const bad = routeFiles.flatMap(([p, src]) => tags(src, "PageHeader")
      .flatMap((h) => [...h.matchAll(/\bt\("([^"]+)"\)\}\s*<\/(?:Button|ButtonLink)>/g)])
      .map((m) => (en as Record<string, string>)[m[1]] ?? "")
      .filter((text) => /^(Add|New|Post|Create)\b/.test(text))
      .map((text) => `${p}: ${text}`));
    expect(bad).toEqual([]);
  });

  it("ends no empty title with a full stop", () => {
    const keys = routeFiles.flatMap(([, src]) =>
      [...src.matchAll(/(?:\bempty|emptyTitle|<EmptyState\s+title)=\{t\(([^}]*)\)\}/g)]
        .flatMap((m) => [...m[1].matchAll(/"([^"]+\.[^"]+)"/g)].map((k) => k[1])));
    expect(keys.length).toBeGreaterThan(40);
    expect(keys.filter((k) =>
      [en, es].some((words) => (words as Record<string, string>)[k]?.endsWith(".")))).toEqual([]);
  });

  it("leaves \"nothing matches\" to the table", () => {
    const bad = routeFiles.filter(([, src]) =>
      tags(src, "DataTable").some((tag) => /emptyTitle=\{[^}]*\b(q|narrowed|filter(s|ed|ing))\b/.test(tag)));
    expect(bad.map(([p]) => p)).toEqual([]);
    const words = Object.entries(en).filter(([k, v]) => /^No .* match(es)? (these|the (current )?)filters/.test(v) && k !== "");
    expect(words).toEqual([]);
  });

  // Owner, 2027-01-01: "we should have all basics on the shared table".
  // A list held whole is searched by the table; one its server pages
  // must ask that server, so the page has to hand it a box.
  it("gives every paged list a search box", () => {
    const own = new Set([
      "../components/AuditTable.tsx", // hands on what its page gives
      "../routes/ItemPage.tsx", // one item's prices, by date
      "../routes/Transactions.tsx", // its box is over the figures too
      "../routes/TransactionItems.tsx",
      "../routes/ItemMovement.tsx",
    ]);
    const bare = routeFiles.filter(([p, src]) => !own.has(p)
      && ["DataTable", "AuditTable"].some((name) => tags(src, name).some((tag) =>
        /\spage=/.test(tag) && !/\ssearch=|\{\.\.\./.test(tag))));
    expect(bare.map(([p]) => p)).toEqual([]);
  });

  it("turns the table's own search off only where it would be in the way", () => {
    const off = routeFiles.filter(([, src]) => src.includes("search={false}")).map(([p]) => p);
    expect(off.sort()).toEqual([
      "../components/StoreBookPaymentTypes.tsx", // a form
      "../routes/AdminTimeClock.tsx", // one person's days
      "../routes/CountStock.tsx", // the scan box above
      "../routes/Customers.tsx", // the page's own box above
      "../routes/PurchaseInvoices.tsx", // opened under a vendor's row
    ]);
  });

  it("shows a day in a list only through the column's kind", () => {
    const bad = routeFiles.flatMap(([p, src]) =>
      [...src.matchAll(/render: \(\w+\) => (?:<span[^>]*>\{)?format(?:Date|DateTime|Timestamp|DayLabel)\(/g)]
        .filter((m) => !src.slice(Math.max(0, m.index - 14), m.index).includes('kind: "date"'))
        .map(() => p));
    expect(bad).toEqual([]);
  });

  it("draws every search box with the kit SearchInput", () => {
    expect(routeFiles.filter(([p, src]) => !isCounterPicker(p)
      && p !== "../components/ui/SearchInput.tsx" && /type="search"/.test(src)).map(([p]) => p))
      .toEqual([]);
  });
});

// The third round (2027-01-01, owner: "make UI overall better,
// consistent and robust"). UI-STANDARDS §3, §7b.
describe("nothing too small, nothing stranded", () => {
  const sheets = import.meta.glob(["../**/*.css"],
    { query: "?raw", import: "default", eager: true }) as Record<string, string>;

  it("sets no text under 0.7rem", () => {
    const small = (src: string) => [
      ...src.matchAll(/font-?size:\s*["']?(\d*\.?\d+)(rem|px)/gi),
    ].filter(([, n, unit]) => Number(n) > 0 && Number(n) < (unit === "rem" ? 0.7 : 11));
    expect(Object.keys(sheets).length).toBeGreaterThan(50);
    expect(Object.entries({ ...sheets, ...sources })
      .flatMap(([p, src]) => small(src).map((m) => `${p}: ${m[0]}`))).toEqual([]);
  });

  it("gives buttons, fields and code our own fonts", () => {
    expect(shellCss).toMatch(/:where\(button, input, select, textarea\) \{ font-family: inherit; \}/);
    expect(shellCss).toMatch(/:where\(code, kbd, pre, samp\) \{ font-family: var\(--db-font-mono\); \}/);
  });

  it("keeps the trail on a page that loads or fails", () => {
    // A day book keeps its own bar; these draw the trail in a part of theirs.
    const own = /\/(EditDailyBook|Dashboard|SectionHub|Departments|ReturnChecks|ReturnCheckBatches|ReturnCheckParties|Transactions|TransactionItems)\.tsx$/;
    const bare = Object.entries(sources)
      .filter(([p]) => p.startsWith("../routes/") && !own.test(p))
      .flatMap(([p, src]) => src.split("<PageShell").slice(1)
        .map((rest) => rest.split("</PageShell>")[0])
        .filter((page) => !/<PageCrumbs|\{(head|top)\}/.test(page))
        .map(() => p));
    expect(bare).toEqual([]);
  });

  it("leaves the space between a page's blocks to PageShell", () => {
    expect(Object.entries(sources)
      .filter(([p, src]) => /<Page(Shell|State)\b[^>]*\sgap=/.test(src)
        && !/\/(EditDailyBook|StoreBookDay|PageState)\.tsx$/.test(p))
      .map(([p]) => p)).toEqual([]);
  });
});

describe("one set of speeds", () => {
  // Owner, 2027-01-01: "the speed and everything also needs to be
  // consistent across the board". UI-STANDARDS §5 "Motion".
  const sheets = import.meta.glob(["../**/*.css"],
    { query: "?raw", import: "default", eager: true }) as Record<string, string>;
  // Drawings and examples with a pace of their own, not controls.
  const scenes = /\/(StoreScene|DeskAuthChrome|DayExample)\.module\.css$/;
  // What turns for as long as it takes, and marks that fade slowly.
  const own = /infinite|ds-busy-words|db-left-here|\bring\b|0\.001ms/;

  it("types no speed and no curve of its own", () => {
    const bad = Object.entries(sheets).filter(([p]) => !scenes.test(p)).flatMap(([p, src]) => (
      [...src.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/(?:^|[\s;{])((?:transition|animation)(?:-[a-z-]+)?:[^;}]*)/g)]
        .map((m) => m[1])
        .filter((rule) => !own.test(rule))
        .filter((rule) => (
          // A wait before it starts may be typed (the last time in a layer).
          /cubic-bezier|\bease(-in|-out)?\b(?<!--ds-ease)/.test(rule)
          || rule.split(",").some((layer) => /\d(ms|s)\b/.test(layer) && !layer.includes("var(--ds-dur-"))
        ))
        .map((rule) => `${p}: ${rule}`)
    ));
    expect(bad).toEqual([]);
  });

  it("opens every panel and menu by the kit's movement, so each one also closes", () => {
    const contents = routeFiles.flatMap(([p, src]) => (
      [...src.matchAll(/<(?:Popover|DropdownMenu)\.Content([\s\S]*?)>\n/g)].map((m) => [p, m[1]])
    ));
    expect(contents.length).toBeGreaterThan(5);
    expect(contents.filter(([p, props]) => !p.endsWith("/AddMenu.tsx") && !props.includes("ds-popover"))
      .map(([p]) => p)).toEqual([]);
    const veils = routeFiles.filter(([, src]) => src.includes("ds-scrim"));
    expect(veils.length).toBeGreaterThan(3);
    expect(veils.filter(([, src]) => !src.includes("ref={leaves}")).map(([p]) => p)).toEqual([]);
  });
});
