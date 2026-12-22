# DineroBook Design System — source of truth

**If you are touching any UI or UX in DineroBook, read this file first.** It is the canonical reference for how the product looks and feels. Do not reach for Bootstrap, Tailwind, Material, or any other library — this system is the house style.

This bundle was exported from [`claude.ai/design`](https://claude.ai/design) and committed here on 2026-04-22. It captures the **dark-first, Robinhood-inspired** direction the product landed on after two iterations with the user.

## TL;DR — the rules

1. **Dark by default, light per person.** `data-theme` is `dark` unless the person chose light (`User.theme_preference`, `ThemeToggle.tsx`). Every surface works in both, through the semantic `--db-*` tokens.
2. **One saturated color.** Neon green `#3fff00` is the ONLY primary accent. Use it for: CTAs, positive values, active nav indicators, the primary chart stroke. Everything else is cool gray so the neon actually reads.
3. **Typography.**
   - **Space Grotesk** — display / headlines / brand wordmark / stat values (`--db-font-display`)
   - **Inter** — body + UI labels (`--db-font-body`)
   - **JetBrains Mono** — every number, timestamp, ID, ticker, section eyebrow (`--db-font-mono`)
4. **Surfaces.** Five near-black layers (`--db-bg`, `--db-bg-elevated`, `--db-bg-raised`, `--db-bg-input`, `--db-bg-popover`). Pure `#000` is reserved for full-bleed hero/video only.
5. **Elevation.** Dark = subtle border + inner glow. **Never** drop shadows on cards. Neon glow is reserved for the active/hover states of neon elements.
6. **Radii.** Cards `14-16px`, buttons `10px`, pills `999px`, inputs `10px`.
7. **Emoji is retired for nav.** Nav icons are inline stroke SVGs (`stroke-width:2; stroke-linecap:round; fill:none; currentColor`). Emoji only survives in status/eyebrow prefixes (`⏳ trial ends`, `🔴`, `📣`) and the hero `$` brand mark (which is set as Space Grotesk text, not an emoji).

## How this maps to live production code

The whole UI is the React SPA. The binding rules are in [`UI-STANDARDS.md`](UI-STANDARDS.md) and [`frontend/CLAUDE.md`](../../frontend/CLAUDE.md); this export is the look they came from.

| Design-system asset | Lives in code at |
|---|---|
| `project/colors_and_type.css` (tokens) | `static/design-tokens.css`, names prefixed `--db-*` |
| `project/ui_kits/admin_app/` | `frontend/src/components/` (the shell, `ui/` for the kit) |
| `project/ui_kits/auth/` | the sign-in pages in `frontend/src/routes/` |
| `project/ui_kits/marketing/` | the landing page in `frontend/src/routes/` |
| `project/assets/logo*.{svg,png}` | `static/logo.svg`, `static/logo-192.png`, `static/logo-512.png` |

## When you make UI changes

1. **Read this file and `project/README.md`.** The README in `project/` has the detailed content, voice, and layout rules (8px spacing base, 240px sidebar, how gradients are used, etc.) — don't re-invent them.
2. **Look in `project/ui_kits/`** for the closest existing component. If you're building a new page, find the kit file that matches the surface (marketing/auth/admin) and pixel-reference it.
3. **Add tokens to `static/design-tokens.css`**, never to a single page. If you need a new semantic color, add it as a `--db-*` token, with a value for each theme and a comment explaining its role.
4. **Page styles go in the route's own `<Route>.module.css`**, and only after checking the kit (`frontend/src/components/ui/index.tsx`) for an existing piece.
5. **Preserve the neon discipline.** If you feel the urge to add a second saturated color (blue, purple, gold, whatever) — don't. The single-neon rule is load-bearing for how the brand reads. Use `--db-co-intermex/maxi/barri` for the three company tints when you need the jewel tones; use `--db-info/warning/negative` for state colors; otherwise stay in cool gray.

## Layout of this directory

```
docs/design-system/
├── README.md               ← you are here
├── AGENTS_HANDOFF.md       ← original handoff instructions from claude.ai/design
├── chats/chat1.md          ← the user's full iteration transcript — READ THIS
│                             to understand why we landed on dark+neon
└── project/
    ├── README.md           ← detailed tone, voice, palette, layout rules
    ├── CLAUDE.md           ← engineering invariants from the design side
    ├── SKILL.md            ← skill manifest (note: describes the PRE-pivot
    │                         navy/gold system — ignore the colors in SKILL;
    │                         colors_and_type.css is the source of truth)
    ├── BACKLOG.md          ← deferred design work
    ├── colors_and_type.css ← CSS tokens + semantic type classes
    ├── assets/             ← brand logo files
    ├── preview/            ← small example cards for each token/component
    └── ui_kits/
        ├── marketing/      ← full landing-page UI kit (React components)
        ├── admin_app/      ← in-app shell + dashboard + transfers + daily book
        └── auth/           ← split-pane login/signup layout
```

## Out-of-date notes in the bundle

A few things in the bundle describe an earlier iteration the user rejected. The chat transcript explains the pivot. Skim it if you see a disagreement between files.

- `project/SKILL.md` describes the pre-pivot **navy + gold + cream** palette. That palette is **dead**. Use `colors_and_type.css` + the live `static/design-tokens.css`.
- `project/README.md` has both the pre-pivot visual-foundations section (navy/gold) and the new voice rules. Palette-wise trust `colors_and_type.css`; voice-wise trust the README.
- The bundle's own `CLAUDE.md` (a Flask-era copy of the engineering rules) was removed in the instruction-files cleanup: Claude Code loads any `CLAUDE.md` it finds next to a file it reads, so the stale copy was teaching dead rules. The **repo-root** `CLAUDE.md` and `frontend/CLAUDE.md` are the source of truth.

## Where the work is tracked

The phases that brought the app onto this system are finished. Open design work is in the root [`BACKLOG.md`](../../BACKLOG.md).
