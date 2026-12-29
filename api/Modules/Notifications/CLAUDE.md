# Notifications — rules

> Loaded automatically when Claude reads a file in this folder. The
> module sends email and push (`Services/smtp.py`, `Services/push.py`,
> the digests and reminders) and owns the top-bar bell. Root invariant
> 24 is the one-line version of the bell rules below.

## The bell (owner, 2026-11-04)

The bell in the top bar lists the work waiting for the signed-in person
in the store they are in. Design doc:
https://claude.ai/artifact/Pc5j3drBnTNyPKkLHTLyTq. UI rules:
`docs/design-system/UI-STANDARDS.md` §11.

**How it works.** `GET /api/v2/notifications/bell`
(`Controllers/__init__.py`) calls `build_bell` in
`Services/bell/__init__.py`, which walks the registry `SOURCES`. Each
source the person may see runs one read inside a savepoint; a source
that raises is logged to Sentry and skipped. Items the person dismissed
for today's store day are dropped, the rest sorted overdue first, then
oldest day. Nothing about an item is stored: it is worked out live, so
it disappears the moment its work is done.

**On for every store** since 2026-12-16 (owner): `notification_bell`
is in `PERMANENT_FLAG_KEYS` (api/CLAUDE.md invariant 6), no switch.
No store on the session (the superadmin, a staff login)
→ `enabled: false`.

**Dismissals** are the only rows: `BellDismissal`
(`notify_bell_dismissal`; person, store, item key, store day). One
holds for that store day only, so tomorrow the item is back if it is
still true. `user_id` is not a foreign key on purpose. Each new
dismissal clears the store's rows older than `DISMISSAL_KEEP_DAYS`. A
superadmin "Sign in as" may read the bell but not dismiss (403,
`can_dismiss: false`): hiding a reminder is that person's call.

### Adding a kind of item

1. Add the kind to `BellKind` in `Services/bell/types.py`. A kind is
   `<area>.<thing>`, and it is **never renamed once live**: saved
   dismissals point at it.
2. Write the source in `Services/bell/sources/` and add it to `SOURCES`
   (order = tie-break). It declares `permissions` (every
   `resource.action` needed to FIX the item, at least one, checked
   live), plus `module` (a `module_*` flag, checked against the store
   and the person's own module access) and/or `feature` when the item
   lives behind one.
3. A source **only reads**: no writes, no email, no push, no Stripe, no
   job. One or two indexed queries. It works in the store's day
   (`ctx.today`, the store timezone), never `date.today()`.
4. A source **groups**: "4 bank rows", one item, not four. The key is
   the kind for a grouped item, or `<kind>:<subject>` when each subject
   is dismissed on its own. The dismiss route refuses a key whose kind
   is unknown.
5. Add the item's row to `BELL_ITEMS` in `frontend/src/lib/bellItems.ts`
   (icon, link, and words through `t()` with new `bell.*` keys in
   `frontend/src/i18n/en.ts` and `es.ts`) and run `npm run generate-types`. The SPA table
   is typed by `BellKind`, so a missing row fails the build.
6. Tests in `tests/Modules/Notifications/test_bell.py`: shown when true,
   gone when fixed, hidden without each permission (default role,
   store-level revoke, per-user revoke), hidden with its module or
   feature off, never another store's, dismissed today and back
   tomorrow. `test_bell_registry.py` checks the registry, the SPA
   table and the migration for you.

**Departments missing** (`departments.missing`, owner 2026-12-10:
"missing department ka unko show ho agar koi delete kar deta ha"):
the register's day report sold under a department number in the last
30 store days and no department holds that number (never set up, or
its department was deleted, which frees its numbers). One item for
all such numbers; needs Departments Add and the day close module.
The rule lives once in `DayClose/Services/missing_numbers.py`: the
Departments page lists the same numbers (`GET /dayclose/departments/
missing`), each with "Set up", which opens the department form with
the number and the register's own name for it filled in.

**Payment numbers not set up** (`payment_types.unplaced`, owner
2026-12-15: "har store ka MOP alag hota, map karna parega; jo missing
hoga woh apne ko bata de k bhai yeh set karo"): the register's day
report took money under a payment number (`sales / MOP / n`, non-zero)
in the last 30 store days that is not one of the six every store starts
with (owner, 2026-12-28) and the store has not said what it is on the
Chart of accounts page's Payment types tab. One item for all such
numbers; needs `chart_of_accounts.update`, the day close module and the
`register_day_book` flag (nothing else reads the numbers). The rule
lives once in `StoreBook/Services/payment_types.py` (`unplaced_summary`).

**Prices to check** (`price_book.cost_up`, owner 2026-12-25): a
purchase invoice raised what items cost and their price no longer
reaches the goal, or its margin slipped. One item for all of them (a
price group counts once); needs `catalog.update` and the price book
module; links to the Price book's Prices to check tab. The rule lives
once in `Catalog/Services/price_checks.py`.

**Invoices to verify** (`purchases.to_verify`, owner 2026-12-26):
vendor invoices nobody compared with the paper yet, or changed since:
the Retail P&L waits for them, the stock and the items' costs for what
is new on them. One item for all of them; needs `purchases.update`
and `purchases_verify.update` and the price book module; links to
Purchases' To verify tab. The rule lives once in
`Catalog/Services/invoices.py` (`count_to_verify`).

**ACH pulls to check** (`batches.ach_review`, owner 2026-12-14):
the store's ACH pulls a person must decide on, `review` (two bank
rows fit, or the amount is off) and `not_seen` (the pull day has
passed and no bank debit fits; overdue). One item, linking to
Reconcile's Waiting for the bank tab (`/bank-transactions?tab=expected`,
since 2026-12-16: pulls are answered in Reconcile); needs `batches.update` and the `ach_auto_reconcile` flag
(`api/Modules/Batches/CLAUDE.md`). A
`review` pull whose bank row is on the bank item is left out (one
thing to do, counted once; BankSync INVARIANTS "One engine").

**Personal items** (`PERSONAL_SOURCES`, `PersonalSource`): an item
about the PERSON rather than the store they are in, today only
`store_invite.pending` (another store invited them,
`Auth/Services/invites.py`). It needs no box (it is their own
business), is collected in whichever store they are signed in to (a
session with no store has no bell), and is never dismissed: the dismiss route refuses its
kind (422) and its `BELL_ITEMS` row is `personal: true`, so no
Dismiss button. It goes once the person answers it. Still read-only.

Email and push stay where they are (the Notifications settings page and
the digests above). The bell never sends anything.

## Emails in the reader's language (2026-11-06)

Every email goes out in its recipient's language: Spanish only when
`User.language == "es"` (`email_language(user)`), English otherwise,
so a person who never chose gets exactly what they got before.

* The words are in `Services/email_text.py`: `EN` and `ES`, one key
  per text (subject, plain body, preheader, push, HTML pieces). A new
  English text needs its Spanish twin with the same `{placeholders}`;
  Spanish is the formal "usted".
* Senders work out `lang` once per recipient and use
  `email_t(lang, key, ...)` for the subject, plain body and push, and
  `render_email_template(name, lang=lang, ...)` for the HTML. Dates go
  through `email_date` / `email_datetime`.
* A translated template types no English: text comes through
  `{{ t("key") }}`, or `{{ th("key", x=bold(value)) }}` for a sentence
  with markup (catalog trusted, values escaped). Macros that print
  words are imported `with context`.
* `tests/Modules/Notifications/test_email_text.py` lists the
  translated templates (`TRANSLATED`); a template joins that list when
  it is translated and never leaves it.


## A switch per store email (owner, 2026-12-11)

"Module ki terha card mein dal k switch laga do k chahiye k nahi":
every email a store gets has its own switch on the superadmin store
page, Modules tab → **Emails** (`lib/storeModules.ts`, kind `email`).

* The switches are `email_*` flags in `DEFAULT_FEATURE_FLAGS`, **on by
  default**, resolved with `store_feature_enabled`: nothing changes
  until the superadmin turns one off for a store.
* `store_email_recipients(..., email_flag=...)` returns nobody when
  the store's switch is off (`store_email_allowed`); the daily
  summary, locked-day digest, missed-shift digest and trial reminders
  go through it. Support replies ask `store_email_allowed` for the
  ticket's store (the push keeps the person's own switch);
  announcements leave out the people of a store with them off.
* A person's own switches (Account → Notifications) still apply on
  top. Password reset, invites and the new sign-in alert are an
  account's own mail: no store switch.
* A new store email adds its `email_*` flag, passes it, and joins the
  Emails group (`tests/Modules/Notifications/test_recipients.py`).

Who gets a store alert (owner, 2026-12-11: "admin + store walay ka
kardo switch on honga toh jayega"): every login of the store, any
role, who holds the alert's boxes and has its own switch on
(`store_email_recipients`). The Notifications page shows a person the
rows they would get (`holds_at_own_store`). An alert with no sender
has no switch either: "High over/short" and "Store inactivity" were
removed for that (their four `tenancy_user` columns wait for a drop
in BACKLOG).
