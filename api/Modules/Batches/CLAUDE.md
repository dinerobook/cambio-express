# Batches — ACH batches and ACH auto-reconcile

ACH batch CRUD and linked transfers live in `Services/batches.py`
(invariant 9: `ACHBatch.transfers_total = Σ (send_amount +
federal_tax)`; debit card and payout credits come off the company's
NEXT batch, `credits_for_store`). This file covers the auto-reconcile
added on top (owner, 2026-12-14; plan
https://claude.ai/artifact/6LeANahYUnKZ8pA4TXec9N).

## ACH auto-reconcile

**Opt-in.** Per-store flag `ach_auto_reconcile` (declared off in
`DEFAULT_FEATURE_FLAGS`, read with `opt_in_flag_enabled`). Off →
every read answers `enabled: false`, every write 403 `ach_auto_off`,
the sync hook does nothing, the bell item is hidden, the daily book
pill shows nothing.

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
untagged unless a person tagged it, and remembered as a "no").
Auto batches stay out of the debit card / payout credit chain.

**A typed batch wins.** A batch a person typed on the ACH batches
page for the company, dated in a transfers pull's bank window, covers
that pull (`hand_batch`): the matcher skips it and it shows
`by_hand`, so moving Start from back never makes a second batch. The
setup popup's Start from defaults to 4 weeks back for that reason.

**The store fixes it itself.** The pull popup says why a pull is not
reconciled (`explain`: not_due, no_book, no_words, amount_off,
two_rows, changed, by_hand) with the words and bank window, and on
no_words lets the person edit the bank words and check again in
place. A new reason needs its `ach.reason*` words in the SPA.

**Permissions.** Reads `batches.read`; every write `batches.update`.
Every write route is audited (`audit_operator`, target type
`ach_pull`); matches made by the sync are not audited one by one.

**Not built (BACKLOG):** one bank debit split across several pulls,
a bank account picker per schedule, a bank account shared by several
stores.

SPA: `frontend/src/components/AchAutoReconcile.tsx` (setup and pulls
on the ACH batches page; `AchScheduleModal` is importable on its own)
and `frontend/src/components/AchDayPill.tsx` (the pill on each company
row of the daily book Services box: reading only).

Tests: `tests/Modules/Batches/test_ach_auto.py`,
`frontend/src/components/AchAutoReconcile.test.tsx`,
`frontend/src/routes/EditDailyBook.achPill.test.tsx`.
