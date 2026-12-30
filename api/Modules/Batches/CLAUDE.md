# Batches — ACH batches and ACH auto-reconcile

ACH batch CRUD and linked transfers live in `Services/batches.py`
(invariant 9: `ACHBatch.transfers_total = Σ (send_amount +
federal_tax)`; debit card and payout credits come off the company's
NEXT batch, `credits_for_store`). This file covers the auto-reconcile
added on top (owner, 2026-12-14; plan
https://claude.ai/artifact/6LeANahYUnKZ8pA4TXec9N).

Where it shows (owner, 2026-12-23): the batches are a tab of Money →
Reconcile (`<BatchesTable>`); `/batches` opens that tab, and stays a
page, with its menu entry, only for someone who has `batches.read`
without `bank_sync.read`.

## ACH auto-reconcile

**On for every store** since 2026-12-16 (owner): `ach_auto_reconcile`
is in `PERMANENT_FLAG_KEYS` (api/CLAUDE.md invariant 6), so it has no
switch; it does nothing for a store until a company has an ACH
schedule. The `enabled: false` / 403 `ach_auto_off` paths for a store
with it off are no longer reached.

**One engine.** For every store (`reconcile_one_place` is permanent), the sync
and "Check now" run the matcher through BankSync's `engine.run`:
pulls first, then the bank rules, then the daily book match, and a
debit a rule would tag is never taken on amount alone (BankSync
INVARIANTS "One engine").

**The daily book is never written.** Owner's hard rule: the daily
book is read (`ach_auto.day_figures`, `msb_mt_summary` /
`msb_mt_service` / the money order charge) and nothing else. No
route, sync step or matcher here inserts, updates or deletes a daily
book row, a line item, or a locked day; tests assert the day is
byte-for-byte the same after a match, a locked day included.

**Schedule** (`ACHSchedule`, `msb_ach_schedule`): one row per store,
company and stream (`transfers` or `money_orders`: money orders come
out in their own ACH; bill payments, top-ups and recharges are part
of the transfer pull). `pull_days` is 7 characters, Monday first:
the weekday digit (0 = Monday) of the bank day that takes that sales
day, or `-` for not taken. A pull day falling on a Federal Reserve
holiday moves to the next bank day (`Services/ach_calendar.py`, pure
functions, no table). `parts` are the daily book figures the pull is
made of (`ach_auto.PARTS`, each signed); the default is the FULL
amount (sends + tax + fees, less debit card and payouts, plus bill
payments, top-ups, recharges) because commission comes back the next
month. `tolerance` is the difference that still reconciles by itself.

The schedule is set on the ACH batches page and, the same popup
(`AchScheduleModal`), from a company's popup in Store settings →
Money services (owner, 2026-12-14: MSB setup in one spot), shown there
only with `batches.read` and the flag on; no second copy of the form.

**Pulls** (`ACHPull`, `msb_ach_pull`): stored only once something
happened (reconciled, accepted, review); `waiting`, `not_seen` and
`changed` are worked out live. Expected = Σ parts of the covered days
at the time of reading, so an edited day shows `changed` on a pull
reconciled at the old figure (never silently re-matched).

**Matching** (`run_store`, after every bank sync and on "Check the
bank now"): candidates are debits in the window one bank day either
side of the pull day, not dismissed, not booked to a daily line, with
one of the schedule's bank words (comma-separated, any one counts;
empty = the company name), untagged or tagged with this company's
`mt_ach_<slug>`. A row already tagged with that company's tag (by a
person on the Bank page, or by a bank rule) counts whatever its
words: tagging, or a bank rule that tags, IS how a person points a
pull at a row the words miss. Accepting a row by hand whose
description has none of the words teaches the schedule the bank's
word (`learned_word`: the first letters-only word of 4+ that is not
ACH boilerplate, `_NOT_A_NAME`), so next week's debit matches by
itself; the answer's `learned_word` lets the screen say so.
When no row carries the words at all, ONE untagged debit in the
window for exactly the expected amount (to the cent, tolerance not
applied) that names no other company (`_other_names`: roster names
and other schedules' words) is the pull (`method="amount"`); two
such rows wait for a person. Exactly one candidate equal within tolerance →
reconciled: the bank row is tagged `mt_ach_<slug>` (non-posting,
`post_to_daily=False`), an `ACHBatch` `ACH-<COMPANY>-<YYYYMMDD>[-MO]`
is created as Cleared, and the row leaves To reconcile. Two equal
candidates, or one off by more than the tolerance → `review` (the
bell, `batches.ach_review`). A person may Accept another bank row
(a note is required when the amounts differ) or Unmatch (the row is
untagged unless a person tagged it, and remembered as a "no" for the matcher; the person can still pick it).
Auto batches stay out of the debit card / payout credit chain.

**A guess is looked at again** (live, 2026-12-23: a pull held Monday's
wrong debit while the exact one had come on Tuesday). A pull in
`review` holds the nearest row seen so far, a guess of ours until a
person answers (`_guesses`). Every run works the guesses out afresh:
their rows count as free, so the exact row wins whenever it comes and a
row that is exactly another pull goes to that pull. The rest go nearest
pair first across every pull and stream, so a good guess is never
handed to a pull further off; equally near, it stays where it is. A row
a rule would tag, or a person tagged as something else, is no guess.
When a guess is let go the run looks once more, so one run settles
everything and the next writes nothing. Among rows that carry the
company's words the end is the same whatever came first
(`tests/Modules/Batches/test_ach_guess.py`, random stores). The pull
keeps its batch id while it has a bank row. A batch typed as "another pull" that is exactly the
pull takes it, and the guess's own batch goes; any other stands beside
it. Left alone by this: a reconciled or accepted pull, one a person
unmatched (their "no" stays), and a batch they typed, changed, gave a
status or put sends on (a daily book change still works out a pull
afresh, `replan`).

**A typed batch wins** (owner, 2026-12-22: the bank never stops
typing, the same money counts once, what a person saved stands). A
store types its batches with or without a calendar, and with or
without a bank.
- **One batch covers one pull** (`typed_for`, `_Fits`): of the pulls
  whose bank window holds its date, the one its AMOUNT says (`fit`:
  exact, or within a tenth), else the nearest day. While the nearest
  pull's daily book is not entered, only an exact amount beats its
  nearer day. A money order pull
  only when the amount says so (a batch does not say which of the two
  it is). Pulls from before Start from are in the choice too, so a
  batch typed for one never lands on the calendar's first pull. When its
  own pull is taken it covers another only when the amount says so;
  otherwise it stands alone (`alone`). A covered pull shows `by_hand`.
- **The bank row goes on it** when the typed amount is the pull's money
  (exact, close, or no daily book to compare with): the row of the
  TYPED amount, to the cent, is put on that batch (Cleared, reconciled)
  and no second one is made. The amount, date, reference and notes are
  never touched. **A batch far from the daily book's figure is never
  matched by itself**: the row the book gives is the pull, with its own
  batch, and the typed one stands alone. A row of the typed amount AND
  one the book gives, or a row for another amount, is left to the
  person. One matched before its daily book was entered is let go
  when the book then says it was another pull. Accepting a row by hand
  puts it on the typed batch by the same amounts, else it gets its own.
  No pull takes, as a near miss, a row that is nearer to a
  typed pull still waiting or is a lone typed batch's.
- **Whose batch it is** is `ACHPull.batch_origin`: NULL = DineroBook's,
  the only kind ever rewritten or deleted; `typed`, or `typed_cleared`
  when the bank row cleared it (Unmatch makes it Pending again);
  `edited` = ours, but a person changed a figure or a word on it (PUT,
  `batch_was_edited`; a status alone is not one). An edited one keeps
  its bank row when the calendar's days change, and a review finishes
  by itself once the daily book gives its bank row.
- A typed batch stays in the debit card / payout credit chain, before
  and after its bank row; ours and edited ones stay out.
- **The pull already has a batch**, typed or ours → `POST /batches`,
  and a `PUT` that moves a batch onto it, answer 409 `pull_has_batch`
  naming it. The form offers "Open that batch" or "Save it as another
  pull" (`another_pull: true`): two pulls in one day
  are the person's to say, and the second covers no other pull.

**The store fixes it itself.** The pull popup says why a pull is not
reconciled (`explain`: not_due, no_book, no_words, amount_off,
two_rows, changed, by_hand) with the words and bank window, and on
no_words lets the person edit the bank words and check again in
place. A new reason needs its `ach.reason*` words in the SPA.

**Editing a schedule re-plans its pulls** (owner, 2026-12-15:
"everything needs to work together"). On save (`replan`), a stored
pull whose sales days are no longer the calendar's, or one the
matcher linked by itself that the new figures no longer give, is let
go (tag and batch off, its "no"s forgotten) and the matcher runs at
once, so the bank row is picked up again under the new days. A pull a
person accepted for the same days stays and shows `changed`; a
`changed` pull (schedule or daily book edited) can be accepted again,
anything else done answers `already_reconciled`. A switched-off
schedule is left alone. Every matcher run (each bank sync, "Check
the bank now") does the same for every schedule, so a daily book edit
re-checks an automatic match by itself. Only pulls the matcher still
reaches (`LOOKBACK_DAYS`) are let go, so an old one is never lost.
Unmatch's "no" keeps only the automatic matcher off a row: the
person's picker still offers it.

**A person says which days a pull took** (`Services/ach_days.py`,
`PUT /batches/ach/pull/days`; owner, 2026-12-30). A company late around
a holiday takes two pulls' days in one debit: the Monday pull after
Christmas came out inside Tuesday's, which was then $16,054.95 off with
nothing the store could do. The calendar and the matcher are as they
were; this is the way out when the company does not keep to them.
- **Only the days that differ from the calendar are kept**, on the
  schedule (`ACHSchedule.moved_days`, "<sales day>:<scheduled run>",
  NULL = none; choosing the calendar's own days keeps nothing).
  Everything that asks which days a pull has goes through
  `ach_auto.days_of` / `run_of` / `runs_of`, never `ach_calendar` with
  `pull_days` alone: a new reader that skips them counts a day twice.
- **Every sales day is in exactly one pull.** A day put in leaves its
  old pull; a day left out goes back to its calendar pull or, when that
  is this one or done, to the company's next one. A pull with no day
  left did not run and is not listed.
- **A done pull keeps its days** (reconciled, accepted, or covered by a
  typed batch of its amount): 409 `already_reconciled` for its own,
  `day_taken` for one of its days asked elsewhere. Unmatch it first.
  Days too far from the pull are 422 `bad_days`.
- The pull keeps its bank row and batch (dates and expected follow), and
  reconciles at once when it now adds up; a small difference is still
  answered by the person.
- **Suggested, never moved by itself** (`Days.suggest`): when a run of
  days in a row adds up to the bank row within the small difference (or
  the tolerance), the popup and the Reconcile row offer it ("It covers
  Dec 23 to Dec 28", `suggested_days`), on the empty pull beside it
  too.
- Moving a day never changes what is owed in all, nor the daily book.

**On the P&L** (owner, 2026-12-15). An accepted pull that is off
is bank money the daily book does not have (a $300 bonus the
company kept off the pull). On Accept the person picks its line:
an INCOME `pl_*` line when the bank took less (MT commission in
bank suggested), an EXPENSE one when it took more, or none
(`difference_lines`; a wrong-kind line is `bad_pl_line`; within the
tolerance a picked line books nothing). It is stored on the pull
(`pl_slug`, `pl_cents`), never on the bank row (that stays the
non-posting `mt_ach_*` tag) and never on the daily book. It counts
on that line in the month of the bank row (`pl_differences`, the
same `month_clauses` as every bank row) through
`bank_pl_sums_for_month`, and the line, opened on the P&L, lists it as its
own counted row (`source="ach"`). Unmatch
takes it off.

**Reconcile's answers** (owner, 2026-12-16). A pull off the daily
book is answered on its bank row in Money → Reconcile (Needs you),
never by itself:
- up to the store's **small difference**
  (`Store.ach_small_difference_cents`, NULL = $5.00,
  `ach_auto.small_difference_cents`; Settings → Money services, $0 =
  always ask) it is accepted in one click with `pl_slug =
  "ach_differences"`: the P&L line **ACH differences**, no stored
  column, read live from the bank feed (Monthly `INCOME_FIELDS`), + when
  the bank took less, − when it took more. Bigger refuses
  `not_small`;
- bigger, bank took LESS: "Company credit or bonus"
  (`pl_mt_commission_in_bank`) or open the daily book days;
- bigger, bank took MORE: only open the daily book days ("missing a
  send"): a company never takes more than the money sent, so there
  is no expense answer on Reconcile;
- always "Not this pull" (unmatch). A picked line says why on its own
  (no note needed); with no line the note is still required.

The ACH batches page is the batches' history (MSB group, beside MSB
reports); its pulls cards are gone: pulls are answered in Reconcile,
calendars are set in the company popup of Settings → Money services.

**Owed to each company** (`Services/owed.py`,
`GET /batches/ach/owed?day=`; owner, 2026-12-23, month-end tally). What
the store owed at the end of any day, one row per company and stream,
worked out on read and never stored; the daily book is only read.
- `owed` = the sales days since the calendar's Start from that no pull
  had taken by that day, in the calendar's own `parts`. A day is taken
  on its pull's bank row day (reconciled or accepted; a pull in review
  took nothing yet), or on the date of the batch a person typed for it
  (its amount must be the pull's: exact, close, or no book to compare).
  `late` = the part whose bank window has passed with nothing found.
- `difference` = on what was taken: the daily book, less the bank, less
  the part put on the P&L. Kept apart from `owed` and never dropped: owed
  + difference = the book - what left the bank - the P&L's part. A
  second debit (a lone typed batch, a row tagged `mt_ach_*` by hand) is
  in it; a tagged row and a typed batch for the same money count once.
- **Unknown is null, never $0**: `no_calendar` (the daily book has the
  company, no ACH schedule says when it is pulled), `before_calendar`
  (before `known_from`: days older than Start from may still be owed).
- A book edited today changes the amount of a past day: closing a month
  is a later step of the plan.

The Dashboard's "Recent ACH batches" reads the same figures as the page
(`recent_store_batches`), never `ACHBatch.variance`, which knows only
the linked sends.

**Permissions.** Reads `batches.read`; every write `batches.update`.
Every write route is audited (`audit_operator`, target type
`ach_pull`); matches made by the sync are not audited one by one.

**Not built (BACKLOG):** one bank debit split across several pulls
(two pulls of one company in one debit = put the days together, above),
a bank account picker per schedule, a bank account shared by several
stores.

SPA: `frontend/src/components/AchAutoReconcile.tsx` (the calendar
popup `AchScheduleModal`, opened from Settings → Money services, and
the pull popup `AchPullModal`, opened from Reconcile and from a batch
DineroBook made; `AchPullByKey` when only the pull's key is known),
`frontend/src/components/AchDays.tsx` (the day ticks and the suggested
days in that popup),
`frontend/src/components/ReconcileParts.tsx` (`NextStep`: the
answers on a Reconcile row)
and `frontend/src/components/AchDayPill.tsx` (the pill on each company
row of the daily book Services box: reading only).

Tests: `tests/Modules/Batches/test_ach_auto.py`,
`tests/Modules/Batches/test_ach_pl.py` (the P&L difference),
`tests/Modules/Batches/test_ach_small_difference.py` (ACH differences,
the small difference),
`tests/Modules/Batches/test_ach_typed_batch.py` (typed beside the
calendar, random stores: one batch a pull, whatever came first),
`tests/Modules/Batches/test_ach_replan.py` (editing a schedule),
`tests/Modules/Batches/test_ach_days.py` (which days a pull took, random
picks: every day in one pull),
`tests/Modules/Batches/test_owed.py` (owed to each company, random
stores counted by hand),
`frontend/src/components/AchAutoReconcile.test.tsx`,
`frontend/src/routes/EditDailyBook.achPill.test.tsx`.
