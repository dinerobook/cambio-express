# BankSync — Invariants

> **Read this before editing anything in `api/Modules/BankSync/`,
> `frontend/src/api/bankSync.ts`, `frontend/src/routes/BankTransactions.tsx`,
> `frontend/src/routes/BankRules.tsx` or
> `frontend/src/components/BankRuleForm.tsx`.**
>
> The bank feed is the one place where money enters the books
> without a cashier typing it. A wrong slug, a booking that skips
> the roll-up, or a rule that fires on a closed day silently drifts
> the daily book and the monthly P&L. Every rule below is enforced
> by `tests/Modules/BankSync/` — `test_bank_to_books.py` is the
> end-to-end contract.


## What bank sync is

Stripe Financial Connections pulls a store's bank transactions into
`bank_transaction` (signed `amount_cents`, `description`,
`posted_at`, `stripe_bank_account_id`). The operator — or a rule —
gives each row exactly one **category slug**, and the slug decides
where the money lands in the books.


## The category families — the slug decides everything

`GET /api/v2/bank/categories` is the ONLY source of the picker.
The SPA never carries its own slug list (it did once, and drifted
from what the server accepted). `bank_category_groups` is what the
server lists and `is_valid_bank_category` is what it accepts, and
the second is now DEFINED as "a slug the first offers" rather than
a parallel list — they cannot drift. **Each store is offered only the
businesses it does** (owner, 2026-12-30): the daily book, the Monthly
P&L, the ACH tags and "returned check" need `module_money_services`,
the two Retail groups `module_day_close`. What a row or a rule is still
on and nobody can pick any more (a deleted name, a business switched
off) comes in `past`, for its name only. The one deliberate extra the
validator takes is the unstripped `bank_charge_0210` beside the
`bank_charge_210` the picker offers.

| Family | Slugs | Effect of tagging |
|---|---|---|
| **Daily book** | every `LINE_ITEM_KINDS` key (`check_deposit`, `cash_expense`, `drop`, …) except `BOOK_ONLY_KINDS` (the held-check kinds, which only the daily book's hold / deposit flow writes) | Books a `msb_daily_line_item` on a day's book **through the same service path a cashier's entry takes** (`recompute_line_items_total` → `ensure_daily_report`), so the day's rolled-up column moves at once and the report row is created if the day had none. |
| **Monthly P&L** | `BANK_PL_CATEGORIES` (`pl_credit_card_fees`, `pl_money_order_rent`, …, `pl_other_income_3`) | Touches nothing on tag. The monthly P&L sums these rows straight into the mapped `MonthlyFinancial` column (`bank_pl_sums_for_month`). |
| **Retail P&L** | `rec_<id>` (a name of the shop's own, `retail_expense_category`), `rec_fuel`, `rec_lottery` | Touches nothing on tag; counts on the Retail P&L by booking day, and never on the Monthly P&L: the name picked decides which statement the money is on. Bank charges are on the Monthly P&L; on the Retail P&L in a store without money services. RetailPL CLAUDE.md. |
| **Other** | `BANK_CATEGORIES_NON_POSTING` + one `bank_charge_<last4>` per connected account | A tag only. `held_checks_deposited` is the bank deposit of checks the store held: the cash left on the day of the hold, so nothing is booked — the cashier closes the hold with Deposit in the daily book. `sales_tax_paid` is the sales tax the store pays the state: never income or expense, so never on the P&L (owner, 2026-11-27). The `bank_charge*` family additionally feeds `MonthlyFinancial.bank_charges_total` via prefix match — it predates `pl_*`. |

### The P&L options are the store's, not ours

`BANK_PL_CATEGORIES` maps slug → `MonthlyFinancial` column and
NOTHING ELSE. The operator-facing label lives in
`Monthly.Services.labels`, where the store can change it: a slug is
an identifier and must never move, a label is decoration. Renaming
a line re-labels every option, every tagged row's category and
every rule's target at once, and orphans none of them.

Two rules follow, both enforced in
`tests/Modules/BankSync/test_categories_service.py`:

- **An unclaimed slot is not offered and is not accepted.** The
  five `other_expense_*` and three `other_income_*` columns are
  blank by design; until the store names one on
  `/monthly/categories` it stays out of the picker (a dropdown
  entry called "Other expense 4" is a slug nobody can pick
  meaningfully) and `is_valid_bank_category` refuses it. Naming it
  is what turns it into a category — that is the whole
  add-a-category story.
- **A slug already in use stays offered whatever its name.**
  `_slugs_in_use` reads the store's tagged rows and rule targets,
  so clearing a name later cannot invalidate a rule the store is
  already running.

`taxable_sales` / `non_taxable` are renameable on the P&L but have
NO `pl_*` slug on purpose: the register close already books the
day's sales, and tagging the matching bank deposit into them would
count the same money twice. Do not add one.

`monthly_field_for(slug)` is the single lookup from slug to P&L
column. Daily-book kinds reach the P&L through the daily ledger
(Monthly `Services/daily_feed.py`), never directly — a
`check_deposit` must not ALSO be summed into a monthly column.


## Booking — the daily-book contract

`categorize_transaction(db, txn, slug, post_to_daily=True,
report_date=None, report_date_explicit=False)` in
`Services/categorize.py` is the only write path for a category,
from the endpoint and from the rule engine alike.

1. **Book through the service, never insert a line directly.** The
   pre-K-1 code inserted the `DailyLineItem` and stopped; the day's
   `checks_deposit` never moved and the operator saw nothing on the
   book. `book_to_daily` calls `recompute_line_items_total`, which
   sums the kind, writes the report column, refreshes over/short and
   creates the report row when missing.
2. **Absolute amounts.** The daily book stores positive numbers; the
   kind says in/out. A −$40.00 debit books as a $40.00 cash expense.
3. **A locked day is refused, and the row is left exactly as it
   was.** The lock is checked BEFORE any write. The service raises
   `DailyBookLockedError(report_date)`; the endpoint turns it into
   `409 {code: "daily_book_locked", report_date}` so the SPA can offer
   "open that day" or "book on another day". The rule engine catches
   it and keeps the tag WITHOUT the line (`locked_skipped`). Nothing
   from the bank feed ever edits a closed day — that includes
   REMOVING a line already booked there: untagging, re-tagging to
   another category, or moving the booking to another day all raise
   `DailyBookLockedError(<the line's day>)` before any write
   (uncategorize → the same 409). The SPA tells those apart by the
   date: when it equals the row's `booked_on` it says to unlock that
   day instead of offering another one.

   **One carve-out — checks** (owner, 2026-11-30). With
   `pl_transactions` on, a kind paid by check (`NON_CASH_KINDS`:
   `check_purchase`, `check_expense`, `payroll_check`) books on, and
   comes off, a locked day (`categorize.lock_applies`). A check never
   moves the cash drawer: over/short leaves it out, the carry reads
   only drops + safe, and `refresh_carry` skips the locked day, so the
   day's cash, over/short and opening balance stay exactly as closed
   (only its check line and the "Out" total show the check). The bank
   clears a check days after the day was closed, which is exactly when
   it is filed. A cash line on either side of a re-tag is still
   refused; switch off, everything is refused as before
   (`test_locked_day_check_kinds.py`).

4. **The operator chooses the day; the bank only suggests it.**
   `booking_date_for` resolves in one order and there is no other:
   **this call's `report_date` → the row's stored
   `report_date_override` → `posted_at.date()`.** Remote deposits
   post the next morning and weekend deposits post on Monday; both
   belong on the earlier day's close-out.

   The choice is STORED, not just passed. `report_date_explicit`
   is what says a caller is setting it — a date writes
   `txn.report_date_override`, `None` clears it back to the bank's
   date, and a caller that does not pass it leaves an earlier
   choice alone. Without the column, re-tagging a row silently
   walked its line back to the bank's date, which is the same
   class of bug as the un-rolled total above: the operator sees
   nothing and the day drifts. Only `uncategorize_transaction`
   clears the override on its own — the row is back to untouched.

   On the wire the endpoint reads the tri-state off
   `model_fields_set`, so `{"report_date": null}` and an omitted
   `report_date` are different requests. `BankTransactionRow`
   carries both `report_date_override` and `bank_date` so the SPA
   can offer "use the bank's date" without guessing.
5. **Re-categorizing is idempotent.** The old line is removed and
   its day rolled back; the new line is booked and its day rolled
   up. The new line is created BEFORE the old one is deleted so the
   fresh row never reuses the freed id (SQLite reuses max rowid).
6. **Uncategorize unbooks.** Clearing the tag deletes the line and
   rolls the day back. A line the daily book already deleted by
   hand is a no-op — `booked_on` then reads empty.
7. **`post_to_daily=False` is the operator's opt-out**, not the
   default. The SPA books by default; a daily-book slug that is
   tagged but not booked shows "not booked" so it is visible.

`booked_on` / `daily_line_item_id` on `BankTransactionRow` are
derived from the live `msb_daily_line_item` row, not from the FK
alone.


## Rules — the automation contract

`bank_rule` rows are the operator's automation (Monarch-style):
IF conditions THEN category (+ book). `Services/matcher.py`
decides matches; `Services/applier.py` applies them.

- **Conditions AND together.** Description (`DESC_MATCH_TYPES`:
  `contains` / `starts_with` / `ends_with` / `equals` / `regex`,
  case-insensitive), direction (`credit` / `debit`), absolute
  amount range, account. A condition left unset is "any". A rule
  with NO condition is refused on create (422) — it would tag
  everything.
- **First match wins, in `priority` order (asc, id tie-break).**
  The rules page shows exactly this order; `POST /rules/reorder`
  rewrites priorities as 10, 20, 30… and refuses a stale list
  (409) rather than half-applying it. Do not add a second ordering
  key.
- **Operator rules run before built-ins.** The built-in rules of the
  store's money services bank (`msb_banks.py`; none picked =
  `BUILTIN_BANK_RULES`, Nizari's, as before; see CLAUDE.md) only fire
  on rows no operator rule matched, and NEVER book a line.
- **A rule never overrides a hand-set tag.** Every apply path
  (`apply_rules_to_uncategorized_row`, `apply_rule_to_existing`)
  only touches rows with an empty `category_slug`.
- **A rule shifts the booked day, it cannot name one.**
  `post_date_offset_days` (−31…31, 0 = the bank's date) is added to
  the bank's date by `rule_booking_date` in `applier.py`. A rule
  fires on rows nobody has looked at yet, so an absolute day would
  be meaningless — the absolute day belongs on the transaction. A
  non-zero offset is applied `report_date_explicit`, so the row
  remembers the day even when the booking is skipped for a locked
  day. The offset only decides WHICH day a line lands on, never
  whether one is written: `auto_post` still governs that. A
  calendar-day shift cannot tell a Saturday deposit from a Sunday
  one inside a Monday posting; that case stays the per-transaction
  override.
- **Booking on match** requires BOTH `rule.auto_post` AND the
  caller's `allow_auto_post`: on for freshly-synced rows and for an
  explicit apply; off for the historical backfill during a sync,
  where the daily book may already be reconciled. With bank
  matching on, a rule's tag goes through the same match-first step:
  a sure match links instead of booking (the apply report counts it
  as `matched`), and dismissed rows are never touched.
- **Apply to existing is explicit.** `POST /rules` with
  `apply_to_existing` and `POST /rules/{id}/apply` return
  `{tagged, booked, matched, locked_skipped, maybe_in_daily_book}`;
  the SPA shows the counts. A
  rule saved without it affects only future syncs.
- **The SPA's "Make a rule" prefill** (`lib/bankRuleSuggest.ts`)
  strips digits, dates and reference numbers from the description
  so the suggested `contains` text fires on the next statement, and
  takes the direction from the amount's sign.
- **Match-type names are shared.** The request schema's pattern,
  `DESC_MATCH_TYPES` and the SPA's `MATCH_TYPE_OPTIONS` must agree.
  The SPA once sent `exact` for a backend that only knew `equals`.


### A rule asks first (owner, 2026-12-22)

A person who puts a bank row on a P&L line is stopped when the daily
book already has a typed check of that amount (409
`maybe_in_daily_book`). A rule used to go straight past it, so a
$2,000 rent check typed in the daily book counted $4,000. Now a store
rule and a built-in rule stop at the same place
(`reconcile.TwinGuard`, `tests/Modules/Monthly/test_typed_beside_bank.py`):

- **Held, not tagged.** The row stays untagged in Needs you, reason
  `entries_fit`. "Yes, same money" links it, and the check goes on the
  line the rule had for it (`entry_categories.keep_line`). "No,
  different" is remembered and the rule tags the row at once
  (`engine.release_rows`). A person's `force` is remembered too, but
  only while the row stays on the P&L (`FORCED`, `forget_forced`):
  re-tagged or cleared, the entry can be found again.
- **One check holds one row**, and ONE order says which
  (`plan_twins`), for the rules, a check typed later and "Possibly
  counted twice" alike: rows on a P&L line or that a rule would tag,
  then rows nothing recognises. Inside each, every month settles its own
  checks among its own payments first, then the leftovers go the
  oldest month first, so the next month never moves one that adds up; the check goes to the payment nearest its day,
  then to the oldest row left over (`TwinGuard.settle`). So four $500 rows and one typed $500 check hold back one row
  and the total is right before anybody answers, and money that was in
  twice before keeps its own check: it never holds back a later
  month's row. Random-store tests count it by hand.
- **The check typed later** (`ask_again`, audited as
  `bank_row_asks_again`): the rule-tagged row this entry makes a
  double goes back to Needs you. A row a PERSON tagged (or a built-in
  rule, which leaves no rule id) and a row that was in twice before
  are never touched, and neither is a row of ANOTHER MONTH (typing on one day never moves
  another month's P&L) or one whose rule is off or changed since
  (nothing could put it back). They are listed under "Possibly counted
  twice". Nothing old is changed by itself.
- **The typed check deleted, given another amount, or linked to
  another row** (by a person, or by the match step of `engine.run`):
  the rows that waited on it, and only those
  (`engine.rows_held` before, `release_rows` after; audited as
  `bank_rule_goes_on`), go where their rule says at once, so the
  payment is not missing until the next sync.
- A match of a row the bank later voided holds no entry: the row that
  replaces it meets the check like the first one did.
- Not caught (they were not before either): two typed checks that one
  bank payment covers, and a day typed as one total with no entries.
- `POST /rules/{id}/apply` counts them as `maybe_in_daily_book`.
- Only a check kind can hold a row: a cash entry never reaches the
  bank, and money coming in is never a written check.


## Rule templates — removed (2026-12-04)

The platform rule templates (superadmin Platform → Rule templates,
the store's "Templates" card on Bank rules, and their second place
as Monthly P&L suggestions) were removed. Owner: "store ki taraf
wala kaam ... hum impersonate kar k bana k de den ge q k sub k alag
hota ha": a store's rules are made by signing in as that store,
because every store's are different.

- No route reads or writes `bank_rule_template`; no screen shows it.
- The table and the `BankRuleTemplate` model stay (dropping a table
  from the running database takes its own migration and loses the
  rows). A row left there does nothing: it is never applied, listed
  or suggested.
- A store's own rules are untouched: a rule a store saved from a
  template was always an ordinary `bank_rule` row with no link.
- `BUILTIN_BANK_RULES` (code-level, fire after operator rules) is a
  different thing and stays.


## The bank and its rules (owner, 2026-12-18, Q25–Q28)

The bank a store's money services run through (Settings → Money
services) brings its own rules, its accounts and its transfer words.

- **One list of banks: `msb_banks.catalog(db)`.** The banks in code
  (`MSB_BANKS`: Nizari, Another bank) are the defaults; the
  superadmin's `bank_catalog` rows (System → Banks, `sa_banks`,
  audited) replace a code bank with the same key or add a new one.
  Every reader (`store_msb_bank`, `effective_msb_bank`, Money
  services' list, the matcher, transfer pairing) goes through it,
  never the table. It is read once per transaction (`session.info`,
  forgotten on commit / rollback). An empty table is exactly what
  every store had before.
- **A built-in bank is reset, never deleted** (its row is removed).
  An added bank is deleted only while no store picked it (409).
  A store that never picked a bank runs Nizari as the superadmin
  keeps it.
- **A store turns its bank's rules on or off, nothing else**
  (`PUT /bank/builtin-rules`, `bank_sync.update`, audited;
  `Store.msb_bank_rules_off`, by the rule's words). A rule that goes
  off tags nothing new; a row it tagged keeps its tag.
- **Changing the bank** (Money services, confirmed in a popup) sets
  `Store.msb_bank_since` — the day sent, else the store's today —
  and turns all the new bank's rules on. The bank's rules never
  match a row whose bank day is before it: older rows keep the
  answers they have. Picking the bank that already ran (Nizari for
  a store with none picked) changes neither.
- Editing a bank changes no row already answered; only rows that
  come in afterwards meet the new rules.


## Matching — bank rows already in the daily book

`Services/reconcile.py`. Bank money often arrives days after a
person typed it into the daily book. A bank row that is already on
the books is **linked** to the typed entry, shown as reconciled,
and never booked a second time. `bank_matching` is **permanent**
since 2026-12-16 (owner): on for every store, no switch
(`PERMANENT_FLAG_KEYS`, api/CLAUDE.md invariant 6). The code paths
for "switch off" below are no longer reached.

- **Match first, then post.** `categorize_transaction` looks for a
  sure match BEFORE the lock check and before booking. A sure match
  is linked (`bank_daily_match`, `state="matched"`, `method="auto"`)
  and nothing is booked. Candidates but nothing sure = nothing is
  booked; the row shows "Check match". No candidates = book as
  before. `match=False` skips all of it (the manual match path tags
  an untagged row this way so it does not recurse).
- **What can match** is `MATCH_RULES`: tag → (line kind, direction,
  days before, days after). Deposits and cash from the bank (`check_deposit`,
  `drop`, `held_checks_deposited` → `held_check_deposit`,
  `from_bank`): the bank's date from 1 day before to 7 days after
  the entry's day. Written checks (`check_expense`,
  `check_purchase`, `payroll_check`): same day to 90 days after, and
  an entry typed up to 7 days AFTER the bank paid it (`late`; owner,
  2026-12-22), which is only suggested, never linked by itself, unless the check number is the same.
  The bank's day is
  `bank_date_for` (posted date). Amounts match to the cent.
- **Sure** = exactly one candidate entry and no other bank row
  that could take it, OR a unique check-number hit (number in the
  bank description equals the number in the entry's note).
  **Suggested** = several candidates, an untagged row with even one
  ("A rule asks first"), or 2–4 same-day entries of
  one kind that add up (searched only on days with ≤ 12 entries).
  A person confirms with "Yes, same money" (`method="confirmed"`)
  or "No, different" (`state="rejected"`, never suggested again).
- **One entry, one bank row.** An entry already matched, or a line
  the bank feed itself added, is never a candidate. The match
  endpoint re-checks everything (one kind, one day, direction,
  exact sum, window, not taken → 409 `entry_taken`,
  `already_on_books`, `already_matched`).
- **A link moves no money**, so matching to an entry on a locked
  day is allowed. "Keep typed entry" (`/use-entry`), which REMOVES
  the bank's line, is refused on a locked day (409) and needs
  `daily_book.delete` as well as `bank_sync.update`. (A bank row on
  a P&L line has no line to remove; see "In twice".)
- **The daily book side.** Adding a matchable entry looks for a
  waiting bank row (`match_new_line`); changing its amount or
  deleting it drops its links (`drop_matches_for_line`) and looks
  again. Re-tagging a bank row to another kind drops its links;
  un-tagging drops them. The day's line list carries `in_bank`
  (`added` / `matched`) + `bank_date` for the "In bank" pill.
- **Status per row** (`books_states`): `added` (the feed booked
  it), `matched`, `suggested`, `not_on_books`, `dismissed`, or ""
  (not a matchable tag). `?books=review|matched|dismissed` filters
  the list with the same rules in SQL (`books_clause`), and the list
  carries `books_counts`.
- **To reconcile / Reconciled** (owner, 2026-11-11). The Bank page
  opens on rows that still need a person and moves the rest to a
  Reconciled tab: `?tab=to_reconcile|reconciled` ("" = every row),
  with `to_reconcile_count` / `reconciled_count` worked out inside
  the same filters (the tab cleared). ONE rule decides,
  `to_reconcile_clauses`: switch on = the `review` status above;
  switch off = no category yet. Void and dismissed rows are never to
  do. `reconciled` is defined as NOT that rule, so the two tabs split
  the list with no row in both or neither. The bell's bank item
  and the dashboard's Monthly P&L tile count with the same function
  (`to_reconcile_count`) — never a second copy. Nothing is
  stored: untagging, unmatching or restoring a row moves it back.
- **Dismiss** (`POST /transactions/dismiss`, `ids` XOR `before`) is
  the clean-up for old rows already handled by hand: a dismissed row
  is never matched, booked, tagged or touched by rules
  (categorize / uncategorize → 409 `transaction_dismissed`). Only
  rows still to review are dismissed; the rest come back as
  `skipped`. It needs the single-switch `bank_dismiss.update`:
  Admin by default, never employees or owners unless granted on
  purpose. `/restore` undoes it.
- **In twice** (`possible_doubles`, `GET /reconcile/doubles`): a
  line the feed added AND a typed entry with the same kind, amount
  and window; or a bank row on a P&L line AND a typed check of that
  amount (`bank_entry` null; "Yes, same money" = `use-entry`, which
  has nothing to remove, so `bank_sync.update` is enough). Listed
  only, never deleted automatically; Needs you says how many.
- **Sync feeds it.** A sync looks back `LOOKBACK_DAYS` (30) or to
  the account's newest row minus a day when older, capped at 90 —
  late-posting banks used to be missed. Stripe's
  `financial_connections.account.refreshed_transactions` webhook
  syncs that account (`sync_after_stripe_refresh`, no second refresh)
  and every sync ends with `reconcile_store` when the switch is on.
  There is no scheduled job; the webhook is the automatic trigger.
- Every match endpoint answers 403 `matching_off` while the switch
  is off, and writes an audit row.


## Returned checks — the bank row and the typed check count once (`return_checks.py`)

Owner, 2026-12-23: a returned check shows in the bank and is often
typed by hand too. The two are one event.

- The row's answer is `returned_check` (tag, never posts, never on the
  P&L); `ReturnCheck.bank_transaction_id` points at the row. The money
  reaches the P&L only through the check (Monthly INVARIANTS "Returned
  check gain/loss").
- **By itself** on every sync and every check saved: only when exactly
  one check, or one batch as a lump sum, fits the amount and the days,
  and the bank's words say a check came back. Otherwise the row asks
  (`review_reason = returned_check`): one of these, add it as a new
  check, or not a returned check (`not_returned_check`, never asked
  again).
- **A rule waits** while a typed check may be the row (`holds`).
- A row already on a P&L line that may be a returned check is listed
  under "Possibly counted twice" (`possible_doubles`).
- The link lets go when the check's amount changes or it is deleted;
  untagging the row lets go of its checks.
- **Only with money services on.** Off, a returned item is a row like
  any other and takes a name of the shop's ("Bad checks"). A rule that
  books on the MSB daily book, a Monthly P&L line or an ACH tag waits
  too, and that book is neither matched nor asked about; on again, all
  of it goes on.
- Reading or changing it needs the bank box AND `return_checks.read`
  (the checks carry customers' names); audited.
- A customer paying back by Zelle, wire or check is another row:
  `returned_check_paid`, not income.

## One engine — every bank row, one order (`engine.py`)

Owner, 2026-12-16 ("one place to reconcile", plan
https://claude.ai/artifact/VShVteRwKxb89MzfxjqZYJ). **Permanent, on for
every store** (owner, 2026-12-16: "a full feature without any
switches"): `reconcile_one_place` is in `PERMANENT_FLAG_KEYS`, so every
resolver answers on and a stored off is never read. The "off" branches
left in `sync.py` / the run routes are unreachable.

The bank sync, "Match now" (`POST /bank/reconcile/run`) and ACH
"Check now" (`POST /batches/ach/run`) all call `engine.run`, which goes
in ONE order over the whole store:

1. **A person's answer stands** — a tagged, matched, accepted or
   dismissed row is never touched (each step already skips them).
1b. **Transfers between the store's own accounts** (`transfers.py`,
   see "Transfers" below) pair before anything else can take a side.
1c. **Returned checks** (`return_checks.link_store`) link next, and
   again after the rules when a rule tagged one.
1d. **Vendors' invoices** (Catalog `bank_rows.after_sync`, only with
   Purchases on; `api/Modules/Catalog/SCENARIOS.md` "The bank row that
   paid it"): a check whose number and amount are an invoice's is joined
   to it. A row an invoice fits is never an ACH pull on amount alone. Of
   the rows a rule puts on the Retail P&L, one waits for each invoice
   whose check or vendor the bank names (`Papers.keep_back`), and one the
   rule took before the invoice came goes back to Needs you
   (`bank_rows.ask_again`): a rule's tag is no person's answer. A row whose
   invoice was changed waits for a person, whatever a rule says.
   **Whoever gives a bank row an answer holds the store first**
   (`bank_rows.hold`), a rule and an ACH pull too, before it writes
   anything, and reads the row after that: else it ends with a name and
   somebody else's link.
2. **ACH pulls** (`ach_auto.run_store`, when `ach_auto_reconcile` is on
   and a schedule exists) before any rule, so a store rule's auto post
   can never book a money transfer pull onto the daily book. A debit a
   store or built-in rule would tag is **never taken on amount alone**
   (`run_store(ruled=...)`): rent of the same amount stays rent, and a
   row with the bank's transfer words is never an ACH pull.
3. **Bank rules** on untagged rows; only rows this sync inserted
   (`fresh_ids`) may auto post, as before.
4. **ACH again** when a rule put an `mt_ach_*` tag on a row.
5. **Daily book match** (`reconcile_store`, when `bank_matching` is on).

### Transfers between the store's own accounts (owner, 2026-12-16)

Money moved from one of the store's accounts to another is neither
income nor expense, and never the daily book. The bank's
`transfer_words` (`msb_banks.py`; Nizari: "PC CU TRANSFER", so a store
with no bank picked has them too, "another bank" none) start both
lines, which land the same day. `transfers.pair_store` pairs an
untagged row with the words, out of one account, with an untagged row
with the words, into a DIFFERENT account of the same store, same
amount, same bank day: both get `internal_transfer` (a non-posting
tag, off the P&L) and `transfer_pair_id` = the other row's id. Answer
`transfer`, with `transfer_account` (the other side's label).

- **No other side** = the money left the business (owner): the row
  stays in Needs you with reason `transfer_alone` and the person tags
  it like any row, so it counts on the P&L. A later sync still pairs
  it while it is untagged.
- **A person re-tags or clears either side**: `transfers.release`
  clears the other side's `internal_transfer` tag (back to Needs you)
  and sets both `transfer_pair_id` = 0, so no sync pairs them again.
  NULL = never paired.
- Owner put money in / took money out is never picked by the engine,
  only by a person (owner, Q15). Pairing between two of the owner's
  stores: later (owner, Q13).

The sync no longer runs rules row by row; it
collects the fresh ids, migrates the legacy `bank_charge` tags, then
runs the engine in its own try / rollback (a fault never fails a sync).
The engine writes the daily book only where the rules always did (a
store rule's auto post on a fresh row); the ACH step only reads it.

**One count.** The bell's ACH item leaves out a pull in `review` whose
bank row is on the To reconcile list (`engine.ach_rows_to_review`): it
is that row's to-do, counted once by the bank item.

**One answer per row.** `BankTransactionRow`
carries `answer` (`on_books` | `ach` | `pl_line` | `tag` | `dismissed`
| `void` | `vendor_invoice` | `to_review`), `review_reason` for a row
still to review (`ach_amount_off` | `entries_fit` | `not_on_books` |
`vendor_invoice` | `no_rule`), `vendor_payment` (the invoices it paid, or
the likeliest that fit, for who may see Purchases) and
`ach_pull` (company, stream, day, state, expected, and the daily
book `days` it is made of) when a pull found
the row — worked out live by `engine.answers`, never stored. `test_reconcile_engine.py` holds this contract.

**The Reconcile page.** Money → Reconcile (`/bank-transactions`,
once called Bank transactions; the list answers `one_place: true`)
is an inbox (owner, 2026-12-16): tabs **Needs you** (the to-review
rows) / **Done** / **Waiting for the bank** (Expected), no All. On
Needs you each row asks its question with the answers on the row
("What to do", `NextStep`: an ACH pull's answers, Batches CLAUDE.md
"Reconcile's answers"; the match picker; the category picker with
"Make a rule"); Done shows the category and "What it is"
(`AnswerCell`). Rows open to one panel (`RowPanel`: the answer, the
daily book match, the ACH pull popup). The SPA only shows what the
server decided; every answer goes through the routes that existed
before (accept / unmatch a pull, match, categorize).

**Expected** (`GET /bank/reconcile/expected`, `engine.expected`,
bank_sync.read; ACH rows also need batches.read): what the books say
should reach the bank and has no bank row yet, newest first: ACH pulls
waiting, not seen, changed, or in review with no bank row; checks
written to vendors (Purchases on; also needs purchases.read); and daily
book check deposits and held check deposits from the last 35 days
that no bank row matched or booked (`not_seen` once past a few days,
else `waiting`). Read only; `expected_count` on the list feeds the
tab. **A cash drop is never expected** (owner, 2026-12-19): it is money
dropped in the office, and it tallies the daily book against the
companies' reports, not the bank.


## Daily balances (owner, 2026-12-23, month-end tally)

`Services/balances.py`, table `bank_daily_balance`: one row per account
and day, for the month-end tally (step 2 of the plan
https://claude.ai/artifact/Nt8K43Hm5hgB8M5W4zHmp7).

- **The day is the bank's, in the store's time**: the store day of
  Stripe's `as_of`, never the day it was read. Later that day replaces
  earlier; an older balance never replaces a newer one.
- **Unknown is never $0.** No balance, no currency match or no `as_of`
  = no row. The read (`balances_on`, `GET /bank/balances?day=`,
  `bank_sync.read`) gives the day's balance, else the last one before it
  with its own date, else null; `complete` is true only when every
  account has that very day.
- **One place saves it**: `upsert_fc_account` (connect, Refresh, sync,
  webhook) calls `save_daily_balance`.
- **The sync's step** (`update_daily_balances`, after the rows are
  committed): save the balance Stripe has ready, then ask for the next
  one, at most once a store day per account
  (`balance_refresh.last_attempted_at`), because Stripe may charge for
  each. A refresh is asynchronous: the `refreshed_balance` webhook
  saves it at once; without that event the next sync saves it, still on
  its own day. A fault is logged and never fails or delays the rows.
- A balance is the bank's posted money at `as_of`, not at midnight: a
  reader that needs the close of a day moves it by the bank rows
  between, it does not assume.


## Audit

Every mutating endpoint writes an operator-audit row through
`_audit_bank_action`: categorize / uncategorize
(`target_type="bank_transaction"`), rule create / update / toggle /
delete / apply / reorder (`bank_rule`), connect / disconnect /
refresh / sync / rename (`bank_account`), and match / reject /
unmatch / use-entry / dismiss / restore / match-now
(`bank_transaction`). Amounts stay out of the
summary; the slug and whether a line was booked go in.


## Cross-module dependencies

- **DailyBook** — booking uses `recompute_line_items_total` and
  respects `locked_at`. If the lock semantics or `LINE_ITEM_KINDS`
  change, the booking path changes with them. See
  `DailyBook/INVARIANTS.md` → "Cross-module dependencies".
- **Batches** — `bank_pl_sums_for_month` also sums the accepted ACH
  pull differences a person put on a `pl_*` line
  (`ach_auto.pl_differences`, Batches CLAUDE.md "On the P&L"); the
  pull's bank row keeps its non-posting `mt_ach_*` tag.
- **Monthly** — `bank_pl_sums_for_month` is the feed;
  `Monthly/INVARIANTS.md` → "Category 3" owns the conditional-lock
  rule (the bank's figure wins while it has tagged rows, a refund
  taking off its line; else the typed value). Adding a
  `pl_*` slug = one `BANK_PL_CATEGORIES` row whose column is in
  `EDITABLE_MONTHLY_FIELDS` + `INCOME_FIELDS` / `EXPENSE_FIELDS`
  AND in `MONTHLY_LINE_DEFAULTS` (the picker renders the store's
  name for the column, so a column with no default name has no
  label to fall back to).
  `Monthly.Services.labels` owns every operator-facing P&L name;
  this module imports it and never keeps its own copy.
- **Batches** — the `mt_ach_*` tags are what the ACH module
  reconciles against; they never post. Besides Intermex / Maxi /
  Barri, every company on the store's roster gets its own
  `mt_ach_<slug>` (`_other_options`, `bank_category_label`). ACH
  auto-reconcile (`api/Modules/Batches/CLAUDE.md`) tags a matched
  pull with it (`post_to_daily=False`) after every sync, never on a
  row booked to a daily line, and untags it on Unmatch unless a
  person tagged it.


## Test surface

```bash
pytest tests/Modules/BankSync/ tests/Modules/Monthly/ tests/test_monthly_locked_fields.py -q
cd frontend && npx vitest run src/lib/bankRules.test.ts src/lib/bankRuleSuggest.test.ts \
  src/routes/BankRules.test.tsx \
  src/routes/BankMatching.test.tsx src/routes/EditDailyBook.inBank.test.tsx
```

`test_reconcile_engine.py` covers the one engine (order, the
amount-alone guard, the sync, both buttons, row answers, switch off).
`test_reconcile_tabs.py` covers the To reconcile / Reconciled tabs
(both switch states, undo, counts, scope, access, the bell agreeing).
`test_matching.py` covers matching: the switch, every tier and
window, direction, sums, check numbers, the daily-book hooks,
review / reject / unmatch, locked days, doubles, dismiss, the
permission split, the lookback and the webhook.

`test_bank_to_books.py` covers the booking roll-up, the locked-day
refusal at both layers, `report_date`, uncategorize, the categories
endpoint, the 422 on unknown slugs, `booked_on`, apply-to-existing,
`/apply`, `/reorder` and the monthly feed.
`test_posting_date.py` covers the booking-day rules specifically:
the resolution order, the override surviving a re-tag, the explicit
clear, the untouched row after a locked-day refusal, and the rule's
day shift including the locked case. If one of those fails you have
changed a contract above — update the test AND this file.

## Bank rows on the Monthly P&L

With `pl_transactions` on (Monthly INVARIANTS "Transactions"), the
monthly P&L sums `pl_*` / bank-charge rows by their booking day
(`charges.month_clauses`), skipping dismissed and void rows, and the
categorize endpoint refuses (409 `maybe_in_daily_book`) to put a row
on a P&L line when a same-amount daily book entry may be the same
money, until `force: true`. The bell and the dashboard tile share
`to_reconcile_count`.

### Store categories (`plc_<id>`)

With `pl_transactions` on, the picker's P&L group also lists the
store's own categories (`custom_categories.category_options`), and
`is_valid_bank_category` accepts a `plc_<id>` slug only for an active
category of THIS store. They count on the Monthly P&L (Monthly
INVARIANTS "Store categories"), never in `bank_pl_sums_for_month`.
