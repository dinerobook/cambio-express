# DailyBook — Invariants

> **Read this before editing anything in `api/Modules/DailyBook/`,
> `frontend/src/routes/EditDailyBook.tsx`,
> `frontend/src/routes/DailyBookSettlements.tsx`, or `frontend/src/api/dailybook.ts`.**
>
> The daily book is the per-store, per-day money-flow ledger.
> Real US dollars depend on it being correct. Casual edits to "fix"
> something here can silently drift the monthly P&L, the over/short
> calculation, the bank-deposit envelope, or the federal-tax
> withholding without any visible UI signal.
>
> Every rule below is enforced by tests in
> `tests/Modules/DailyBook/`. Breaking one of these invariants will
> break a test. If you find yourself needing to break a rule, the
> change deserves its own design discussion + a separate PR — don't
> sneak it in as a "small fix".


## What the daily book is

One row in `msb_daily_report` per `(store_id, report_date)` capturing
every dollar that moved through the store that day. The
`DailyReport.over_short` field is what the operator literally cares
about — "did the cash drawer reconcile?" Everything else in this
module exists to compute it correctly.

The store closes the day by **locking** the report (`locked_at` set
to a timestamp + `locked_by` set to the admin's user id). Once
locked, the row is immutable until an admin unlocks it.


## Data model

Six tables, three of them line-item-shaped:

| Table | What it holds |
|---|---|
| `msb_daily_report` | The per-day P&L stub. One row per `(store, date)`. |
| `msb_daily_line_item` | Generic time + amount + note rows keyed by `kind`. Backs every list-shaped section of the book (drops, deposits, cash purchases, etc.). |
| `msb_daily_drop` | Legacy bespoke table for outside-cash drops. **Preserved for historical data; new writes go through `msb_daily_line_item` with `kind='drop'`.** Don't add new code that reads from this table — see `Services/kinds.py` line 40-44. |
| `msb_check_deposit` | Same story as `msb_daily_drop` — legacy, preserved for history, new writes go through `msb_daily_line_item` with `kind='check_deposit'`. |
| `msb_mt_summary` | Per-(store, date, company) money-transfer roll-up: amount, fees, commission, federal_tax. With `msb_mt_service`, source of truth for `DailyReport.money_transfer`. |
| `msb_mt_service` | Per-(store, date, company, service) bill payments / top-ups / recharges: amount, fees. See "Services". |

The `DailyReport` row has ~25 dollar columns. They fall into THREE
categories, and **the category determines whether you can write to
the field directly**.


## The three field categories — DO NOT MIX THEM UP

### Category 1: Operator-editable

The cashier types these directly into the form. Writable via
`PUT /api/v2/daily/{store_id}/{report_date}`. The canonical list
lives in `api/Modules/DailyBook/Services/reports.py` ::
`EDITABLE_REPORT_FIELDS` and must be kept in sync with the
frontend's `EDITABLE_KEYS` in `EditDailyBook.tsx`.

```
taxable_sales, non_taxable, sales_tax,
bill_payment_charge, phone_recargas, boost_mobile,
money_order_fees, check_cashing_fees,
return_check_hold_fees,
forward_balance, rebates_commissions,
cash_deposit, safe_balance
```

Plus `notes` (text, separate parameter).

**Retired from the editor (2026-10-09):** `bill_payment_charge`,
`phone_recargas` and `boost_mobile` no longer show as boxes in the
In column on new days. They stay in `EDITABLE_REPORT_FIELDS`, in
`total_receipts` and in the API: a day that already has an amount in
one of them still shows that box (only that one), so old totals are
unchanged and the value can be corrected. Pinned by
`test_retired_in_fields_still_read_save_and_count` and
`EditDailyBook.receipts.test.tsx`.

**`forward_balance` is conditionally operator-editable** (and can
be explicitly overridden — see "Operator override" below). It is in
`EDITABLE_REPORT_FIELDS` (so the schema accepts it), but it only
honours the operator's value on the store's **first logged day**.
From the second logged day on it is **auto-carried** — see
"Forward-balance carry" below.

### Category 2: Line-item-derived

These columns are the **sum of `msb_daily_line_item` rows** with the
matching `kind`. The mapping is canonical in
`api/Modules/DailyBook/Services/kinds.py` :: `LINE_ITEM_KINDS`:

| `DailyReport` field | `msb_daily_line_item.kind` | Operator action |
|---|---|---|
| `return_check_paid_back` | `return_payback` | Record a customer paying back a bounced check |
| `cash_purchases` | `cash_purchase` | Petty-cash purchase out of the drawer |
| `cash_expense` | `cash_expense` | Cash paid for an expense (utility bill, etc.) |
| `check_purchases` | `check_purchase` | Wrote a check for a purchase |
| `check_expense` | `check_expense` | Wrote a check for an expense |
| `other_cash_in` | `other_cash_in` | Catch-all ad-hoc receipt |
| `other_cash_out` | `other_cash_out` | Catch-all ad-hoc payout |
| `outside_cash_drops` | `drop` | Cashier dropped excess cash to the safe / ATM |
| `checks_deposit` | `msb_check_deposit` | Trip to the bank with checks |
| `from_bank` | `from_bank` | Cash pulled from the bank into the drawer (multiple bank runs per day) |
| `money_order` | `money_order` | Money orders sold — one aggregate entry per day or one entry per money order, operator's choice |
| `payroll_expense` | `payroll_cash` | Payroll paid in CASH — a real daily disbursement |
| `checks_held` | `check_hold` | Checks cashed for a client and HELD to deposit later — the cash left the drawer today, so it counts in Out and over/short exactly like `checks_deposit`. Always open (see "Held checks") |
| `held_checks_deposited` | `held_check_deposit` | Held checks reaching the bank on a later day — **in NO total** (the cash left on the day of the hold); only created linked to a hold |
| `payroll_check` | `payroll_check` | Payroll paid by CHECK — **excluded from total_disbursements and over_short** (a check doesn't move drawer cash); exists only to feed the monthly P&L's `check_payroll` line |

**These fields are NOT writable via the daily-report PUT.** They get
recomputed by `_recompute_line_items_total` on every line-item
add / delete / edit. If you try to PUT them, the schema's
`extra="forbid"` rejects with HTTP 422 — and that 422 is INTENTIONAL.

### Category 3: Cross-table-derived

Only one field today:

| Field | Source | Endpoint |
|---|---|---|
| `money_transfer` | Sum of `msb_mt_summary` rows + `msb_mt_service` rows for `(store, date)` — the In column's **Services** box | `PUT /api/v2/daily/{store}/{date}/mt-breakdown` |

`money_transfer` is treated like Category 2 by the daily PUT — it's
NOT in the writable schema. Try to PUT it and you'll 422. This
was a real bug in `EditDailyBook.tsx` (had `money_transfer` in
`EDITABLE_KEYS`, save broke with 422); see test
`test_put_rejects_extra_fields`.


### Services (bill payments, top-ups, recharges)

The In column's **Services** box (it was "Money transfer") holds every
service a transfer provider handles at the counter, one tab each:
Money transfer (`msb_mt_summary`: amount, fees, federal tax,
commission) and Bill payments / Top-ups / Recharges (`msb_mt_service`,
`service` ∈ `SERVICE_KINDS` = `bill_payment`, `top_up`, `recharge`:
amount and fee only). Rules, enforced in
`Services/mt_breakdown.py::replace_mt_breakdown` and pinned by
`tests/Modules/DailyBook/test_mt_services.py`:

- `DailyReport.money_transfer` = transfers + services for the day.
  A provider's total across its services is what its cash drop is
  checked against, so they are never split into separate In lines.
- `services` omitted (null) on the PUT leaves the day's services
  untouched **and still counts them** — the Intermex import only
  knows transfers and must not drop a bill payment. A list replaces
  them all; `[]` clears.
- Zero lines are not stored; two lines for one company + service
  merge. An unknown service key is a 422 (schema) /
  `UnknownServiceError` (service).
- Same lock and permission rules as the transfer rows
  (`daily_book.update`, locked day → 403), same audit row
  (`replace_mt_breakdown`, summary lists `services=Company:service`).
- A day with no `msb_mt_service` rows reads exactly as before.

The box's **Money orders** tab is a service like the others:
`msb_mt_service` rows with `service = "money_order"`, amount + fee per
company, so they count in `money_transfer` and in the company's total
(the number its cash drop is checked against). The tab lists only the
active companies that sell money orders —
`Transfers.Services.store_money_order_companies`, driven by the
nullable `tenancy_store.companies_money_orders_off` CSV (NULL / empty
= every company sells them, so no store loses the tab on deploy) —
plus any company that already has a saved money order row that day.

Each Money orders row also takes an optional **count** (how many
were sold, `msb_mt_service.item_count`, NULL when not typed). It is
not money and is in no daily total; the Monthly P&L multiplies it by
the company's charge per money order (Settings → Money services) and
takes that off the money order fees (Monthly/INVARIANTS.md
"Category 2c"). A row is kept when its amount, fee OR count is
non-zero; a negative count is a 422.

**Which companies each tab lists** comes from Store settings → Money
services, per company: what it handles (transfers, bill payments,
top-ups, recharges, money orders), stored in the nullable
`tenancy_store.mt_company_settings` JSON (`{name: {"services_off":
[...]}}`; NULL = every company handles everything, so no store sees a
change on deploy). The read answers `service_companies`
(`Transfers.Services.store_service_companies`). It is **display only**:
a tab always keeps a company with a saved or imported figure that
day, the save sends every row as before, and no total changes.

Older days are untouched: their `money_order` line items (column
`money_order`) and typed `money_order_fees` still count in
`total_receipts` exactly as before, and the tab shows them under
"Earlier entries" (the entries stay editable, the fee stays a form
field) whenever they are non-zero. Nothing creates new `money_order`
line items any more; the kind stays in `LINE_ITEM_KINDS` so those
days keep working. The box's tile total is
`money_transfer + money_order + money_order_fees`, as before.

The old `bill_payment_charge` / `phone_recargas` / `boost_mobile`
columns are separate and retired from the editor (see Category 1).

### Debit card and payouts

Each company row on the Money transfer tab (`msb_mt_summary`) has two
more figures, both typed by the operator and both coming **OFF** the
company's total:

- `debit_card_cents` — the part of the company's sends paid on its
  card terminal. No cash came in (the company credits it on the
  statement invoice).
- `payouts_cents` — cash paid out to recipients for that company. It
  left the drawer.

```
MoneyTransferSummary.individual_total =
    amount + fees + commission + federal_tax − debit_card − payouts
```

So `DailyReport.money_transfer`, the Services tile and the By company
figure are the company's **cash**, the number its cash drop is checked
against, and over/short tallies: a payout lowers receipts by exactly
the cash that left the drawer. Rules, in `Services/mt_breakdown.py`
and pinned by `tests/Modules/DailyBook/test_mt_debit_card_payouts.py`:

- Both columns are nullable; NULL (every row saved before 2026-10-13)
  reads as 0, so no saved day's total moved. A write stores NULL, not
  0, when the figure is 0.
- Neither may be negative (schema 422), and debit card may not exceed
  amount + fees + federal tax (`MTRowError` → 422).
- A row is kept when ANY figure is non-zero (a day of only card sends
  nets to 0 cash and is still stored).
- A company can net negative (payouts beat its sends); so can the
  Services total.
- `total_receipts` / `total_disbursements` formulas are unchanged —
  `money_transfer` simply carries the net.
- The Intermex import keeps the saved commission / debit card /
  payouts of every company, its own included
  (`ReportImport/Services/commit.py`) — the report carries none of
  them.
- The transfer log's auto values split the same way
  (`summarize_transfers_for_day`: `debit_card`, `payouts`,
  `payout_count`); the editor stays manual entry like the other cells.


## The 422 trap — explicit DO-NOT-WRITE list

Any code that constructs the daily-report PUT body MUST NOT include
these fields, or the request 422s:

- `money_transfer` (Category 3 — mt-breakdown endpoint)
- `return_check_paid_back` (Category 2 — return_payback kind)
- `cash_purchases` (Category 2 — cash_purchase kind)
- `cash_expense` (Category 2 — cash_expense kind)
- `check_purchases` (Category 2 — check_purchase kind)
- `check_expense` (Category 2 — check_expense kind)
- `other_cash_in` (Category 2 — other_cash_in kind)
- `other_cash_out` (Category 2 — other_cash_out kind)
- `outside_cash_drops` (Category 2 — drop kind)
- `checks_deposit` (Category 2 — check_deposit kind)
- `from_bank` (Category 2 — from_bank kind)
- `money_order` (Category 2 — money_order kind)
- `payroll_expense` (Category 2 — payroll_cash kind)
- `payroll_check` (Category 2 — payroll_check kind)
- `checks_held` (Category 2 — check_hold kind)
- `held_checks_deposited` (Category 2 — held_check_deposit kind)

Plus the database-managed fields (id, store_id, report_date,
locked_at, locked_by, updated_at) and the computed properties
(total_receipts, total_disbursements).


## Money storage — INTEGER CENTS (P0-3)

Every money column on `DailyReport` (all 28), plus
`DailyDrop.amount`, `CheckDeposit.amount`, `DailyLineItem.amount`
and the four `MoneyTransferSummary` columns, is stored as
`<name>_cents` (BigInteger). The dollar-named attributes are
`DollarView` descriptors (`api/Core/Money.py`) — getters return
dollars, setters accept dollars, so Python call sites and ORM
kwargs keep the dollars contract and the API keeps speaking
dollars. Rules:

- SQL expressions (`func.sum`, filters, `order_by`) MUST use the
  `_cents` columns — a dollar name in a query fails loudly.
  Convert back with one `/ 100.0` around the whole aggregate.
- Exact math uses the cents twins: `total_receipts_cents`,
  `total_disbursements_cents`, `computed_over_short_cents`,
  `MoneyTransferSummary.individual_total_cents`. The dollar
  properties below are views over these.
- The three historical one-shot line-item backfill migrations
  (from_bank, money_order, payroll_cash) read the old Float
  columns — correct at their point in the chain; their direct
  characterization tests are retired (skip-marked) because the
  live schema no longer has those columns.

## Math invariants — characterization

`DailyReport.total_receipts` (Python `@property`):
```
total_receipts = taxable_sales + non_taxable + sales_tax
                + bill_payment_charge + phone_recargas + boost_mobile
                + money_transfer + money_order + money_order_fees
                + check_cashing_fees + return_check_hold_fees
                + return_check_paid_back
                + forward_balance + from_bank + other_cash_in
                + rebates_commissions
```

`DailyReport.total_disbursements` (Python `@property`):
```
total_disbursements = cash_purchases + cash_expense
                    + check_purchases + check_expense
                    + outside_cash_drops
                    + cash_deposit + checks_deposit
                    + payroll_expense + other_cash_out
                    + checks_held
```

`checks_held` was added 2026-10-09 (NULL, read as 0, on every
earlier row, so no existing day's totals moved).
`held_checks_deposited` is deliberately absent from both formulas
and from `computed_over_short` — see "Held checks".

`payroll_check` is deliberately absent from BOTH formulas and from
`computed_over_short` — payroll paid by check doesn't move drawer
cash. It flows only into `MonthlyFinancial.check_payroll` (see
Monthly/INVARIANTS.md).

`DailyReport.net` (in the read response):
```
net = total_receipts - total_disbursements
```

`MoneyTransferSummary.individual_total`:
```
individual_total = amount + fees + commission + federal_tax
                 − debit_card − payouts
```
(`debit_card` / `payouts` added 2026-10-13, NULL = 0 on every earlier
row — see "Debit card and payouts".)

**Do not change these formulas** without coordinating with the
monthly P&L module (`api/Modules/Monthly/`), which sums these into
monthly totals.


## Over/Short is DERIVED — never typed

`DailyReport.over_short` is the day's **cash-drawer reconciliation**,
computed server-side, **not** an operator-editable field. It mirrors
the master spreadsheet's "Over All Over-(Short)" (Total Payouts −
Total Receipts), expressed as a pure *cash* reconciliation:

```
over_short = total_disbursements
           - check_purchases - check_expense    # paid by check → not cash
           + safe_balance                        # cash retained overnight
           - total_receipts
```

- **Positive = OVER** (a little surplus cash — the normal, healthy
  state). **Negative = SHORT** — the books say more cash should be on
  hand than there is → a miscount or data-entry error. Operators
  reconcile by entering the counted `safe_balance`; O/S then falls out.
- Check purchases / expenses are **excluded** (they move a check, not
  the cash drawer). `safe_balance` is **included** as a payout because
  it's cash kept back — and it becomes tomorrow's opening
  `forward_balance` via `carry_forward_from`.
- **Single source of truth:** `DailyReport.computed_over_short`
  (Models). The stored `over_short` column is repopulated from it on
  every mutation path that can change an input:
  `update_daily_report` (report PUT), `recompute_line_items_total`
  (line-item add/edit/delete), and `replace_mt_breakdown`
  (money-transfer changes). `_summarize` recomputes it at read time
  from the carry-adjusted totals so the displayed value tracks a
  prior-day edit before this day is re-saved — same treatment as
  `net`.
- **`over_short` is NOT in `EDITABLE_REPORT_FIELDS` and NOT on
  `DailyReportUpdateRequest`.** Sending it in the PUT is a 422 (see
  the 422-trap parametrize in `test_dailybook_controllers.py`). The
  frontend never sends it — it reads the value off the report row and
  shows it read-only.
- **`net` in the digests is `receipts − disbursements`, NOT
  `+ over_short`.** The daily-summary email and locked-day digest show
  Over/Short as its own line; adding it into `net` would double-count
  (over_short already folds in safe balance + payouts vs receipts).
- Nothing downstream reads the stored column alone: see "A day nobody
  counted" below.

**If you change this formula** (e.g. the app grows the field set to
match more of the spreadsheet), update `computed_over_short`, the
`_summarize` mirror, the `test_over_short_*` cases, and this section
together.


## A day nobody counted

Owner, 2026-12-22. While the safe balance is empty the formula above
calls every dollar of the drawer missing. That is not a loss, but it
was taken off the month's profit as one. **An over / short is a figure
only once the cash was counted.** ONE rule decides,
`Services/cash_count.py` (`settle`, read through `cash_counts` /
`day_over_short`); nothing sums or shows the bare `over_short` column.

- **Counted** = a safe balance is typed; or the safe is empty because
  the cash was put away (a deposit or a drop) and what is off is small:
  within 10% (`SMALL`) of what was put away, or less than all of it on
  a locked day, and never over 10% of the drawer's opening cash. So a
  small drop during the day is not a count, and neither is a float left
  in the drawer and not typed. A store that puts everything in the bank
  every few days is judged on the days since it last did.
- **Not counted** adds nothing anywhere, no loss and no gain, and waits
  for the next count.
- **The next count covers the waiting days.** Their cash is in it, so
  the figure is the cash at that count, less the opening cash of the
  first waiting day and everything in and out between. It is dated on
  the day of the count: **what is entered later never changes a day
  already past**, so no finished month moves by itself. Cash that never
  turns up is a loss on the day the count finds it.
- **A day nobody filled in** (all it holds is cash from the bank and
  checks deposited, which the bank feed books) is the one guess: what
  that cash was used for may never have been written down, so the truth
  lies between two readings, that day left out and that day as it
  stands (`nearest`). The one nearer zero is taken; when leaving it out
  turns a loss into a gain, or the other way round, by more than a slip
  (1% of the cash counted), the figure is 0. A closed day (nothing
  moved) changes nothing. A day with one figure of a person's own on it
  is taken as entered: a withdrawal with nothing against it is then
  really missing.
- **An opening cash that is not the carry** (live, 2026-12-22: a book
  left for weeks, taken up again with its opening cash typed, showed
  the whole gap as profit). It may be a person's own count or a few
  dollars put right, and the row does not say which. So that day is
  read both ways, with the uncounted days before it and afresh from its
  own opening cash, and the figure nearer zero is taken: it can never
  be further from zero than the day's own. Both readings go on until a
  count is made. A locked day nobody pinned only keeps an older carry:
  it is read with the days before it, like any other. A row with no
  pin and an opening of 0 (saved before the carry was stored) takes the
  carry instead; a locked one keeps the figure it was locked with.
- **A new start**: a store's first count after days with no count and
  no opening cash typed, or a count after more than 31 uncounted days
  (`MAX_WAITING`), is believed only while small (10% of the cash
  counted). Beyond that it gives no figure and the next one counts
  from it.
- **Read from an anchor**: `cash_counts` starts at the last day with a
  safe balance typed before the range (`reports_since_last_safe`), or
  the store's first day. A window of "the last few days" made two pages
  disagree.
- **Known limits.** A store that never types a safe, never locks, and is
  always more than 10% off stays "not counted". A safe forgotten beside
  a big deposit, on a day that opened with nothing or was locked, can
  read as a small short and come back as an over at the next count. A
  loss next to a day with only bank cash on it is read as small as the
  two readings allow. Cash missing on uncounted days can show
  smaller, not at all or as a small over when the next opening cash is
  typed by hand: the person said what the drawer held.
- Readers: the Monthly P&L (and everything on `summarize_monthly`: the
  dashboard, the range view, the tax pack), the calendar and the day
  page (`over_short_counted`, `counted_with`, `over_short_brought`), the daily and
  locked-day emails, the platform's big over / short alert, the tax
  pack's day file (empty cell).
- Nothing is stored and no day is changed: the column, the carry and a
  locked day stay as they were.

`tests/Modules/DailyBook/test_cash_count.py` (random stores checked
against what was really over or short, and that no past day moves).


## Forward-balance carry

`forward_balance` is the opening cash a day starts with. It is
**auto-carried from the previous logged day**:

```
forward_balance(today) = prior.outside_cash_drops + prior.safe_balance
```

where `prior` is the most recent earlier day whose cash was **counted**
(`find_kept_prior` / `is_kept_day`: a safe balance, cash deposit or
drop on it). "Previous *counted* day", not "yesterday" and not "the
previous row": a store closed Sunday carries Saturday's close into
Monday whether or not a Sunday row exists. A row with none of those
figures is a day nobody closed — made only because something landed
on that date (a return-check payment dated Sunday, a bank-feed entry,
a lone entry, an empty closed day that was locked). Its zero safe
means "never counted", so the carry passes **through** it; it used to
read $0 from it and open the next day at $0 (review 2026-11-06). A
counted day with an empty safe (everything deposited) still carries a
real $0.

Rules:

- **First day** (no counted day before it): `forward_balance_auto` is
  `False`. The operator seeds the opening balance by hand and the
  field is editable. If no day was ever counted, the latest earlier
  row holding a typed opening balance stands in as the prior (a first
  day seeded before anything was counted).
- **Every later day**: `forward_balance_auto` is `True`. The editor
  renders the field read-only; `update_daily_report` **ignores any
  client-sent `forward_balance` and forces the carried value**, so a
  stale or tampered form can't clobber it (same posture as the auto
  sales-tax field).
- **Back-filling before the first day.** Saving a counted day earlier
  than the store's first day makes it the new first day; the old first
  day's typed opening balance is then **pinned** (an override, see
  below) so the carry does not silently replace it. An uncounted
  earlier day pins nothing — the old first day stays the first day.
- **The stored columns are kept current** (`refresh_carry`). Every
  writer that changes a day — the daily PUT, a line-item add / edit /
  delete (cashier, Return Checks, bank feed: all through
  `recompute_line_items_total`), the Services box (`replace_mt_breakdown`)
  — re-stores that day's `forward_balance` + `over_short` AND those of
  the days after it up to and including the next counted day (the
  only days whose carry can move: the carry reads drops + safe, never
  a forward balance). So the calendar (`summarize_period`), the
  Monthly P&L's over/short line, the daily email and the owner
  dashboards, which read the stored columns, agree with the day's own
  page. A day first made by a line item stores the carry, not $0.
- **A locked day is frozen** (owner, 2026-11-06: a locked day was
  reconciled). `refresh_carry` skips it, and `summarize_report` /
  `summarize_period` show its STORED opening cash even when an earlier
  day is corrected later; `forward_balance_carry` still reports what
  the chain would carry now. To take the correction: unlock, save.
  `lock_report` stores the day's carry + over/short as it locks, so it
  freezes the numbers on screen.
- An unlocked day's read (`summarize_report`, and `summarize_period`
  walking the range forward) uses the fresh carry, so it is right even
  for a row stored before `refresh_carry` existed.
- **`forward_balance` does NOT feed the Monthly P&L.** Monthly's
  `Services/daily_feed.py` sums purchases, expenses, payroll, sales
  and fee lines (see Monthly/INVARIANTS.md "Daily feed") — never `forward_balance`,
  `safe_balance`, or `outside_cash_drops`. So the carry only affects
  the daily book's own receipts / net / over-short display.

### Operator override (M-1)

The carry has no answer for a store migrating mid-month, cash moved
outside the book, or a locked prior day that is known wrong. So one
day at a time can be **pinned**:

- `forward_balance_override_cents` is NULL for every normal day —
  "follow the carry". A value pins that day's opening cash.
- **A bare `forward_balance` in the payload is STILL ignored** when
  a carry exists. That is the stale-form guard and it stays. Only
  the explicit `forward_balance_override` key pins anything; send
  `null` on that key to release the day back to the carry.
- **The carry keeps being computed** and is returned as
  `forward_balance_carry` on every read. This is what makes the
  override safe: correct yesterday and the carry moves while the
  pin does not, so a diverged chain is visible on screen instead of
  looking like a bug. The editor colours the gap.
- `forward_balance_auto` now means "the carry is deciding this
  number" — it is False on the first logged day AND whenever an
  override is in force, because both put the field back in the
  operator's hands.
- **An override never cascades.** `carry_forward_from(prior)` reads
  `prior.outside_cash_drops + prior.safe_balance` and never
  `prior.forward_balance`, so pinning Monday changes Monday's
  receipts / over-short and nothing downstream. Tomorrow opens with
  what today actually CLOSED with.
- **The pin lands in the stored column** too, so every downstream
  reader (owner dashboards, tax export, daily-summary email) sees
  the same opening balance the editor shows without knowing that
  overrides exist.
- It **persists until explicitly released** — saving any other
  field leaves it alone, or it would not be an override.
- A locked day still refuses it: the lock is the kill-switch and an
  override is an edit.

If you change the carry formula, update `carry_forward_from`,
`test_dailybook_services.py` (the `test_forward_balance_*` cases),
`test_forward_balance_override.py`, and this section together.


## Lock rules

`locked_at` is the kill-switch:

- `locked_at IS NULL`: the report is writable. Cashier can edit
  fields, add/remove line items, edit notes.
- `locked_at IS NOT NULL`: **every write to this report and ANY of
  its line items is rejected with HTTP 403** + the message
  `"Daily report is locked — unlock it before editing."` — including
  the `notes` field. This is by design (see
  `test_put_rejects_locked_report`); a locked report is an
  archived close-out.

**A locked day is view only — no carve-outs** (owner's rule,
2026-10-13). Closing a lent / borrowed entry, moving its settle-by
date, and closing or re-dating a held check were allowed on a locked
day from 2026-10-08; they are refused now like every other edit. A
return or a held-check deposit still books on the (unlocked) day the
money moves, so locking the original day never strands it.
`GET /settlements/open` carries `day_locked` on each entry so the SPA
hides Change date / Close for an entry whose own day is locked.

The one field outside the book: `DailyLineItem.pl_category`, the
Monthly P&L line an expense / purchase entry counts on (Monthly
INVARIANTS "Daily entries on another line"). It moves no money in
the daily book (amount, day, drawer and totals stay as locked), so
the Monthly P&L may set it on a locked day (owner, 2026-11-27). It is
never written by a daily book route.

Writers outside this module that touch a day's book honour the same
lock: a return-check payment can't be added to or removed from a
locked `paid_on` day (409, `ReturnChecks.Services`), and the bank feed
can't book onto a locked day or remove a line it booked there
(untag / re-tag → 409, `BankSync/INVARIANTS.md` rule 3) — except a
check (`NON_CASH_KINDS`: check purchase, check expense, check
payroll) with `pl_transactions` on (owner, 2026-11-30): it moves no
drawer cash, so the bank row that clears it books on the locked day
it belongs to while over/short and the opening balance stay as
closed. A cashier's own line-item routes still refuse every kind.

The line-item routes enforce this on create, update AND delete
(`_refuse_locked_day` in the controller). Create and delete used to
skip the check — the SPA hid the buttons, the API did not refuse.

To re-open: `POST /api/v2/daily/{store}/{date}/unlock`. Lock and
unlock each need `daily_book.update` AND `day_lock.update` — the
"Lock / unlock days" switch on People → Roles & access, shared with
the store daily book's lock. Admins always hold it; employees get it
by default (it only bites alongside Edit, which they do not get by
default) and a store admin can turn it off for the Employee role or
one person. Both routes write an operator audit row on a state
change.


## Settlements — cash lent out or borrowed that comes back

An `other_cash_out` given to another store / a friend, or an
`other_cash_in` borrowed from one, can be ticked
`expects_settlement`. It stays OPEN — listed by
`GET /api/v2/daily/{store}/settlements/open` and shown as the
"Owed to us" / "We owe" tiles on every day — until entries of the
opposite kind pointing at it (`settles_item_id`) add up to its
amount, or until the operator unticks it ("Close").
`Services/settlements.py` holds the rules; `add_line_item` /
`update_line_item` / `delete_line_item` enforce them, so every
writer goes through them.

- **The money only moves through the two ordinary kinds.** A return
  is an `other_cash_in` (or a payback an `other_cash_out`) booked on
  the day the cash actually moved, rolled up by
  `recompute_line_items_total` like any other entry. No formula,
  column total, over/short or monthly line changes because of this
  feature, and the open list is never added into a total.
- **Plain entries are untouched.** The three columns are NULL on
  every entry that is not part of a settlement, which is every row
  written before the feature. NULL `expects_settlement` = plain.
- **Pairs**: `SETTLEMENT_PAIRS` — `other_cash_out` ↔ `other_cash_in`.
  Only those two kinds can be marked; a return must be the opposite
  kind of what it settles.
- **A return** must point at a marked entry of the same store, be
  dated on or after it, and not exceed what is still outstanding
  (on create and on edit). A return can't itself be marked.
- **An original** can't be edited below what has already come back,
  and can't be deleted while returns point at it (remove the
  returns first). Unticking it keeps its returns linked and booked.
- **`settle_by`** is optional, only on a marked entry, never before
  the entry's own day. It drives "overdue" in the SPA, nothing else.
- **Lock**: a return is a create on its own day, so a locked day
  refuses it. Closing (`expects_settlement: false`) and changing
  `settle_by` are edits of the entry and are refused while the
  entry's own day is locked (see "Lock rules"; they were allowed
  from 2026-10-08 to 2026-10-13). Once unlocked, a PATCH carrying
  nothing but those two keys touches only the open list: it does not
  recompute or stamp the report.
- `settles_item_id` has no database foreign key on purpose (adding a
  constraint scans and locks the live table); the service is the
  only writer and checks it.


## Held checks — checks cashed today, deposited later

A store cashes a regular client's checks (say on Friday) and keeps
them, depositing them on an agreed later day (Thursday). The
store's Out column treats a same-day `check_deposit` as the stand-in
for the cash paid out for the checks; a held check has to do the
same job on Friday without a bank trip. (Owner's design,
2026-10-09.)

- **Friday: `check_hold`** (On hold tab of the Out column's Check
  Deposits box). Rolls into
  `checks_held`, which is in `total_disbursements` and therefore in
  over/short, exactly like `checks_deposit`. A hold is ALWAYS open
  (`ALWAYS_OPEN_KINDS`: the service sets `expects_settlement` on
  create whatever the client sends); `settle_by` is the optional
  "deposit by" date.
- **Thursday: `held_check_deposit`** (listed under "From checks on
  hold" on the Deposited tab of Check Deposits), created by Deposit
  on the On hold tab's list of checks on hand, linked to the hold
  via `settles_item_id`. Rolls into `held_checks_deposited`, which is
  in **no** total: the cash already left on Friday. It records the
  deposit so the day matches the bank statement, nothing more.
  `SETTLES_ONLY_KINDS`: it can't exist unlinked (422).
- Everything else is the Settlements machinery above, via
  `SETTLEMENT_PAIRS["check_hold"] = "held_check_deposit"`: partial
  deposits, a deposit can't exceed what is on hand or predate the
  hold, a hold can't shrink below or be deleted while deposits point
  at it, Close and the deposit-by date are refused while the hold's
  day is locked, a deposit is a create on its own day so a locked
  day refuses it (and an unlocked deposit day takes it even when the
  hold's day is locked). A
  cash entry can't settle a hold and a held deposit can't settle
  lent cash.
- **Bank feed**: both kinds are `BOOK_ONLY_KINDS` — never offered or
  booked by bank tagging (it would count the cash twice or leave a
  deposit tied to no hold). The bank deposit is tagged with the
  non-posting `held_checks_deposited` slug instead.
- Two NULL-able columns on `msb_daily_report`
  (`checks_held_cents`, `held_checks_deposited_cents`, migration
  `d8f3b6a2c4e1`); NULL reads as 0, so existing days are unchanged.


## Audit invariants

Every mutation through the FastAPI controllers writes an
operator-audit row via `_audit_daily_action`. The intent is logged,
not the dollar amounts (sensitive numbers like `over_short` and the
disbursement totals stay out of the audit summary). Don't bypass
this — search for `_audit_daily_action` and copy the pattern.

Actions audited today:
- `update_daily_report` (summary: comma-separated list of fields
  the operator touched)
- `lock_daily_report` / `unlock_daily_report`
- Line-item create / **update** / delete. The create summary adds
  `expects_settlement` / `settles=#<id>` for settlement entries; the
  update summary records an `expects_settlement` change.

If you add a new mutation route to this module, add the matching
`_audit_daily_action` call.


## Cross-module dependencies

The daily book feeds:

- **Monthly P&L** (`api/Modules/Monthly/`): sums daily totals into
  the monthly roll-up. Several `DailyReport` fields back specific
  monthly lines via `_BANK_CATEGORY_PL_FIELD`. Changing the field
  set here can break monthly without warning.
- **Transfers** (`api/Modules/Transfers/`): the per-(store,
  date, company) `msb_mt_summary` table is the source of truth for
  `DailyReport.money_transfer`.  Cashier-entered transfers in
  `Transfer` do NOT auto-update `msb_mt_summary` — the operator
  applies them via the MT-breakdown editor (`PUT
  /api/v2/daily/{store}/{date}/mt-breakdown`), which is the only
  write path.  The editor's auto-fill defaults come from
  `summarize_transfers_for_day` reading `Transfer` rows, but
  applying them is an explicit action — that's why a fresh day
  pre-fills with the day's totals and an overridden day keeps
  the cashier's edits.
- **Bank sync** (`api/Modules/BankSync/`): a bank transaction
  tagged with a daily-book kind (by the operator or by a
  `BankRule` with `auto_post`) books a `msb_daily_line_item` of
  that kind on the day's book and rolls the total through
  `recompute_line_items_total` — exactly the cashier's path, so
  `checks_deposit` etc. move at once and the report row is
  created if the day had none. The bank feed **never edits a
  locked day**: booking is refused before any write
  (`DailyBookLockedError` → 409 on the endpoint; the rule engine
  keeps the tag and skips the line). Re-tagging or clearing the
  tag removes the line and rolls the day back. The line's `note`
  is the bank description. See `BankSync/INVARIANTS.md`.
  With the store's `bank_matching` switch on, a bank row that is
  already in the book is LINKED to the typed entry
  (`bank_daily_match`) instead of booked. The line-item create /
  update / delete routes call the matcher (a new entry looks for a
  waiting bank row; an amount change or delete drops its links),
  and the day's line list carries `in_bank` / `bank_date`. A link
  never changes a total, so it is allowed on a locked day. See
  BankSync `INVARIANTS.md` → "Matching".
- **Return checks** (`api/Modules/ReturnChecks/`): recording a CASH
  return-check payback (no other method moves the drawer) creates a `msb_daily_line_item` with
  `kind='return_payback'` whose amount rolls into
  `return_check_paid_back`.

**Net rule**: never make daily-report fields depend on each other
in custom server-side logic. If A depends on B, model that
dependency via the line-item system or a derivation function —
don't fan it out across the codebase.


## What's safe to change

The daily book is conservative. Things that are safe:

- Adding a new operator-editable field: append to
  `EDITABLE_REPORT_FIELDS`, add the column to the model, add an
  Alembic migration, add the field to `DailyReportUpdateRequest`,
  add to `EDITABLE_KEYS` in `EditDailyBook.tsx`. The new field
  shows up in `total_receipts` / `total_disbursements` ONLY if you
  also add it to the `@property` formula.
- Adding a new line-item kind: one entry in `LINE_ITEM_KINDS`, one
  column on `DailyReport` for the rolled-up sum, one migration.
  `_recompute_line_items_total` handles the rest.
- UI changes that don't touch the field set (layout, animations,
  styling).
- Tests pinned to existing behavior.

Things that need a design discussion FIRST:

- Changing the `total_receipts` / `total_disbursements` / `net`
  formulas.
- Changing the locked-day rules (e.g. allowing notes edits when
  locked).
- Adding cross-field validation (e.g. "over_short can't exceed
  $X") — these have a way of being wrong in production.
- Adding a new computed property to the read response.
- Renaming or removing any existing field — historical reports
  depend on the names being stable across the read path.


## Test surface

`tests/Modules/DailyBook/` covers:

- `test_dailybook_controllers.py` — every PUT / POST / GET route,
  including the locked-day 403 + the derived-field 422.
- `test_dailybook_services.py` — `update_daily_report`,
  `ensure_daily_report`, `lock_report`, `unlock_report`.
- `test_dailybook_repository.py` — `find_report_by_date`,
  `list_reports_in_period`.
- `test_line_items_service.py` — line-item CRUD + the
  `_recompute_line_items_total` invariant.
- `test_kinds_service.py` — `LINE_ITEM_KINDS` registry helpers.
- `test_lock_service.py` / `test_locks_service.py` — lock state.
- `test_mt_breakdown.py` — `money_transfer` derivation from
  `msb_mt_summary` rows.
- `test_transfers_summary.py` — Transfer → `msb_mt_summary` recompute.
- `test_audit_coverage.py` — every mutation route writes an
  audit row.
- `test_settlements.py` — lent / borrowed entries, returns, close,
  the lock on create / delete, and the access gates.
- `test_held_checks.py` — holds in Out / over-short, deposits that
  move no cash, partial deposits, the lock, the bank feed exclusion,
  the migration, and the access gates.

Before changing this module, run:

```bash
pytest tests/Modules/DailyBook/ -v
```

If any test fails, you've broken an invariant. Either:
1. Your change is wrong — fix it.
2. The invariant has genuinely changed — update the test AND this
   document AND open a PR that's explicit about the contract
   change.
