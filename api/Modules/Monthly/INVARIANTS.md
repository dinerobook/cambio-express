# Monthly P&L — Invariants

> **Read this before editing anything in `api/Modules/Monthly/`,
> `frontend/src/routes/EditMonthly.tsx`, or `frontend/src/api/monthly.ts`.**
>
> The monthly P&L is the per-store, per-month profit-and-loss
> roll-up that feeds the tax export. Casual edits to "fix"
> something here can quietly drift the year-end numbers, cause
> bank-charges to double-count, or let a tampered client overwrite
> the locked daily-ledger sums without any visible UI signal.
>
> Every rule below is enforced by tests in
> `tests/Modules/Monthly/` and `tests/test_monthly_locked_fields.py`.
> Breaking one of these invariants will break a test. If you find
> yourself needing to break a rule, the change deserves its own
> design discussion + a separate PR — don't sneak it in as a
> "small fix".


## What the monthly P&L is

One row in `msb_monthly_financial` per `(store_id, year, month)`
capturing the per-month roll-up: income lines, purchases,
expenses, the return-check write-offs, bank charges, and the
end-of-month adjustments (over/short, borrowed-money returns,
profit distributed, cash carry-forward).

It is the **bookkeeping output** of the daily ledger — the daily
book is the raw cash flow, the monthly P&L is the accountant-
readable view of the same money rolled up to a month + augmented
with cross-month adjustments.

Unlike `msb_daily_report`, the monthly row has **no lock state**. The
data inputs are locked (see "Field categories" below), but the
row itself stays editable forever.


## Data model

Four tables:

| Table | What it holds |
|---|---|
| `msb_monthly_financial` | The per-month P&L row. ~30 numeric columns + `notes`. UNIQUE on `(store_id, year, month)`. |
| `msb_monthly_own_figure` | The figure a person saved for one line of one month. UNIQUE on `(store_id, year, month, line)`. See "The person's own figure". |
| `msb_monthly_line_label` | What ONE store calls one P&L line. `(store_id, field)` → `label`, UNIQUE. A display layer and nothing else. |
| `msb_monthly_pl_category` | A store's own P&L category (`pl_transactions` only, see "Store categories"). Name, income / expense, archived. |

That's it. Every other table the P&L cares about (both daily books,
`bank_transaction`, the return-check workflow) is read live on every
GET and its sums are written into the matching columns on save.


## Renaming a line — a label, never a column

A store cannot add a P&L column (with `pl_transactions` on it can
add a category of its own instead — see "Store categories"): the columns are what the totals, the
tax export, the daily roll-up and the bank feed are built on, and a
column has to mean the same thing in January and in December. What
it CAN do is name them, through `Services/labels.py` and
`PUT /api/v2/monthly/labels`. The rules:

- **`field` is the identity, `label` is decoration.** Every rule,
  tag, export column and closed month points at `other_expense_1`;
  calling it "Bank Fee" changes what the operator reads and nothing
  else. `test_line_labels.py` asserts a saved month reads back
  identically across a rename.
- **A blank label means the shipped default.** There is no third
  state — clearing a name restores "Other expense 1" rather than
  leaving a line nameless.
- **Only lines the operator types are renameable.**
  `RENAMEABLE_MONTHLY_FIELDS` stays inside the operator-editable
  set (plus `bank_charges_total`, which `update_monthly` writes
  through its own conditional branch). A daily-derived line's name
  belongs to the daily-book kind that feeds it — renaming it here
  would hide where the number comes from — and `return_check_gl`
  belongs to the return-check workflow.
- **`MONTHLY_LINE_DEFAULTS` is the ONE place default names live.**
  The P&L form, the read-only P&L page and the bank-category picker
  all read it. A second copy is how the picker and the form drift.
- **`NAMEABLE_SLOT_FIELDS` is load-bearing, not cosmetic.** The
  eight blank slots are hidden from the bank-category picker until
  they are named — see `BankSync/INVARIANTS.md` → "The P&L options
  are the store's, not ours".


## Money storage — INTEGER CENTS (P0-3)

All 38 MonthlyFinancial money columns are stored as
`<name>_cents` (BigInteger) with dollar-named `DollarView`
descriptors (`api/Core/Money.py`) — Python call sites and the API
keep speaking dollars; SQL expressions must use `_cents`. The
income / expense / net formulas compute in cents
(`total_revenue_cents`, `total_purchases_cents`,
`total_expenses_cents`, `net_income_cents`) with dollar views on
top, so the P&L can never show float-drift phantom cents.

## The person's own figure
(owner, 2026-12-22: "auto fill ho jaye khud, agar garbar ho toh change
kar ke save")

The bank, the daily books and the returned checks fill a line by
themselves. **The box stays open, and what the person saves counts
instead**, for that line and that month, whatever arrives later
(`Services/own_figures.py`, `msb_monthly_own_figure`).

- **Any line can have one**, the daily books' own lines and the
  returned check line too, and so can each of the store's own
  categories (`plc_<id>`). A store with no bank and no daily book types
  its whole P&L.
- **It is saved through `figures`** on the PUT: `{line: dollars}`, only
  the lines the person changed. `null` goes back to the automatic
  figure. A 0 over an automatic figure is a figure; a 0 on a line
  nothing fills is a cleared box and stores nothing. A daily-book line
  that shows a figure stored before the store used the daily book
  counts as filled.
- **It is never mixed with the automatic one**: `MonthlySummary.value`
  answers the person's figure, whole. The automatic one stays readable
  beside it (`auto_figures`, with where it is from; a $0 one is left
  out) with "Use the automatic figure" on the form. `own_lines` names
  the lines a person's figure counts on.
- **The ledger still adds up**: the figure is the line's one counted
  row, and the bank and daily rows under it are listed `typed_wins`,
  not counted.
- **A range that cuts the month** leaves it out whole (it has no day)
  and lists the line in `left_out`.
- A typed column (`TYPED_COLUMNS`) also keeps the figure, so taking the
  row away never brings an older typed number back.
- **A month nobody touched has no row and reads exactly as before.**
- The Categories below say what FILLS a line and what the PLAIN fields
  of the PUT may carry. "Locked" there means a plain value sent for the
  line is left out, never that a person cannot change it.

`tests/Modules/Monthly/test_own_figures.py` (random months against a
hand count).

## The three field categories — DO NOT MIX THEM UP

### Category 1: Operator-editable

The cashier types these directly into the form. Writable via
`PUT /api/v2/monthly/{year}/{month}`. The canonical list lives in
`api/Modules/Monthly/Services/write.py` :: `EDITABLE_MONTHLY_FIELDS`:

```
taxable_sales, non_taxable, bill_payment_charge,
phone_recargas, boost_mobile,
return_check_hold_fees, rebates_commissions,
mt_commission_in_bank,
other_income_1, other_income_2, other_income_3,
credit_card_fees, money_order_rent, emaginenet_tech,
irs_payroll_tax, texas_workforce, other_taxes,
accounting_charges,
other_expense_1, other_expense_2, other_expense_3,
other_expense_4, other_expense_5,
over_short (also daily-fed, 2b), borrowed_money_return,
profit_distributed, cash_carry_forward
```

Plus `notes` (text, separate handling — popped from the payload
before `setattr`).

### Category 2: Daily-ledger-derived

These columns are the **sum of both daily books for the month** —
the MSB daily book (`msb_daily_report`) and the Store daily book
(`retail_store_daily_entry`). The map is canonical in
`api/Modules/Monthly/Services/daily_feed.py` ::
`DAILY_DERIVED_FIELDS`:

| `MonthlyFinancial` field | MSB `DailyReport` | Store `StoreDailyEntry` |
|---|---|---|
| `cash_purchases`     | `cash_purchases`     | `paid_out_purchases` |
| `check_purchases`    | `check_purchases`    | — |
| `cash_expenses`      | `cash_expense` (singular — historic) | — |
| `check_expenses`     | `check_expense`      | — |
| `cash_payroll`       | `payroll_expense`    | — |
| `check_payroll`      | `payroll_check` (skips the daily book's totals by design) | — |
| `check_cashing_fees` | `check_cashing_fees` | — |

Since 2026-12-10 the retail Daily book keeps only the register's own
lines (`StoreBook/CLAUDE.md`), so Cash purchases is its one derived line;
a store's own lines reach the Retail P&L (phase 5), not this one.

**These are NOT plain fields of the monthly PUT** (only `figures`
takes them). Sent as a plain field, the schema's `extra="forbid"`
rejects with HTTP 422 — and that 422 is INTENTIONAL.

**A month with no day in either book keeps its stored values** (a
month saved before the store used the daily book must not read as
zero). Once the month has one day entered, these lines are always
the daily books' sums, on read and on save, unless a person saved
their own figure.
A sheet only a vendor's cash invoice made is no day entered
(`made_by_invoices`, StoreBook): nobody kept that day.

### Category 2b: Daily-fed operator lines

Operator-editable lines the daily books ALSO know. Same presence
rule as the bank feed: the daily books win for a line only when
their sum for it this month is non-zero; otherwise the typed value
stands. `DAILY_FED_FIELDS` in `daily_feed.py`:

| `MonthlyFinancial` field | Fed by |
|---|---|
| `taxable_sales` | MSB `taxable_sales` + Store `taxable_sales` |
| `non_taxable` | MSB `non_taxable` + Store `non_taxable_sales` |
| `return_check_hold_fees` | MSB `return_check_hold_fees` |
| `rebates_commissions` | MSB `rebates_commissions` |
| `over_short` | MSB `over_short` of the days whose cash was counted (DailyBook INVARIANTS "A day nobody counted"; positive = over) — **income** |

The read side lists them (with every Category 2 / 2c line, once the
month has a day entered) in `MonthlyRow.daily_fed`; the SPA fills the
box with it, says "From daily book", and sends only a line the person
changed (`figures`). A stale client that sends the plain field anyway
is not refused (the column is in
the schema so it can be typed in other months) — the server leaves
it out ("Typed beside the bank" below). **The bank feed wins over the
daily feed** for a bank-taggable line (`rebates_commissions`): a
column in `bank_locked` is never in `daily_fed`.

**Bill payments, top-ups and Boost are inside the commission** (owner,
2026-12-23): the company pays them with the commission that reaches the
bank, so counting the daily book's fees too counted the money twice.
`IN_COMMISSION_FIELDS` (`bill_payment_charge`, `phone_recargas`,
`boost_mobile`): the daily book's fees are rows of the month
(status `in_commission`) and count in no total, for every month,
past ones too. A month whose daily book has such a fee reads 0 on the
line whatever an old save copied there. A person's own figure or a
tagged bank row still counts: that is separate income.

**Days nobody counted** add nothing to `over_short`;
`MonthlyRow.uncounted_days` lists them and the page links each one
(empty for a store that counts none; closed days left out). The daily
books speak for this line whenever a day has an over / short, even when
the counts come to 0: a month saved before 2026-12-22 may hold the old
sum in its typed column, and it must not come back as a typed figure.

### Category 2c: Daily-book income with no column

`DAILY_EXTRA_INCOME` — income the daily book records that the P&L
never had a column for. Never stored, never a plain field of the PUT,
always summed live, counted in `total_income`:

| `MonthlyRow` field | Fed by |
|---|---|
| `money_order_fees` | MSB `money_order_fees` (older days) + Services box `money_order` fees, **less** Σ per company of `msb_mt_service.item_count` × the company's charge per money order (`tenancy_store.money_order_charges`, Settings → Money services) |

The money order rule (owner, 2026-10-20): what the store charges on
top of a money order is its own; the company takes the face value
plus its own per-order charge from the bank. A company with no charge
set, or a day with no count typed, takes nothing off — so nothing
changed for any store until it fills both in. `MonthlyRow` carries
`money_order_count` / `money_order_charges` for display only; they
are already inside `money_order_fees`.

Send amounts, federal tax, money order face value and bill payment
amounts pass through to the provider and are NOT income. **Money
transfer fees are NOT income here either** (owner, 2026-10-20): the
companies pay the store's share as a commission deposit at the start
of the next month, which lands on `mt_commission_in_bank` (typed, or
tagged from the bank with a rule). Counting the daily fees as well
would count the same money twice.

### Category 3: Cross-table-derived

| Field | Source | Lock semantics |
|---|---|---|
| `return_check_gl` | `Owners.Services.return_check_monthly_pl` (signed) | The live figure on read, unless a person saved their own; the stored column is overwritten on save |
| **bank-fed lines** — `bank_charges_total` plus any column a `pl_*` bank category maps to (`credit_card_fees`, `money_order_rent`, `emaginenet_tech`, `irs_payroll_tax`, `texas_workforce`, `other_taxes`, `accounting_charges`, `other_expense_1..5`, `mt_commission_in_bank`, `rebates_commissions`, `other_income_1..3`) | `BankSync.Services.bank_pl_sums_for_month` | **Per column, per month** — see below |

`return_check_gl` uses EXPENSE convention: positive value means net
loss for the month, negative means net gain. The OPPOSITE convention
appears in the owner dashboard — see `Owners/Services/return_checks.py`
docstring.

### Returned check gain/loss — paying a check back is NOT a gain

A bounced check is money the store is owed. When the customer pays
back its face amount the store gets its own money back, so that is
$0 on the P&L. The line moves only on:

- **fees collected** — the part of a payback above the check's face
  amount (paybacks pay the face amount first, then the returned-check
  fee), in the month it was paid (`fee_income`);
- **write-offs** — a check marked loss or fraud, for the face amount
  still unpaid, in the month it was marked (`writeoff_total`).

Opened, the line shows the whole story (`MonthlyRow.returned_checks`,
`rollups.story`): came back, paid back, still owed, written off, fees.
Only the last two are the figure; the rest is there so a change on
Returned checks is always seen (owner, 2026-12-23), and the line shows
at $0 while there is anything to tell. A bank row tagged Returned check
is never on the P&L.

`net_gl = fees − write-offs`; `return_check_gl = −net_gl`. The cash
paid back (`recoveries`) is reported on the owner dashboard and the
Returned checks report, never counted as profit. Until 2026-10-21 the
whole payback counted as a gain (a $11,579.75 full payback showed as
an $11,579.75 profit). Months saved under that rule still store the
wrong figure, which is why the read path ALWAYS uses the live
workflow figure for this line, never the stored one.

**Bank-fed lines are the conditional-lock family.** The map from
bank category slug to column is `BANK_PL_CATEGORIES` in
`api/Modules/BankSync/Services/categories.py` (plus the
`bank_charge*` prefix family → `bank_charges_total`).
`bank_pl_sums_for_month` also adds each accepted ACH pull
difference a person put on a `pl_*` line (Batches CLAUDE.md "On the
P&L"; `ach_auto.pl_differences`, the bank row's month). It returns
ONLY the columns that have tagged rows (or such a difference) this
month. For every one of those columns independently:

- **The bank has tagged rows for it this month** → the bank's
  figure wins; the value the operator typed for that column waits
  under it. The read side reports the column in
  `MonthlyRow.bank_locked` and returns the LIVE sum (a row tagged
  after the last save shows without a re-save, and the totals
  include it — "trust the ledger, never the stored value").
- **The bank is silent on it** → the operator's typed value wins,
  exactly as before. Stores on the Basic plan (no bank sync) keep
  typing every line.

**A refund takes back what it refunds** (owner, 2026-12-22). A line's
bank figure is its rows' signed sum read by its half
(`charges.pl_cents`; `plc_` categories by their section): $200 out and
$50 back on an expense is $150, not $250. It may come to 0 or below;
the bank still speaks for the line then.

### Typed beside the bank (owner, 2026-12-22)

**A column a person can type holds only what a person typed.** The
page reads the bank and the daily books live, so `update_monthly`
never writes their figures into an `EDITABLE_MONTHLY_FIELDS` column or
`bank_charges_total`, and leaves out a value sent for a line they
speak for this month (it is their own figure coming back). Before
this, any save wrote the bank's sum over a typed number, and moving
that bank row to another line afterwards counted it on both. A month
saved before 2026-12-22 may still hold such a copy: it cannot be told
from a typed number, so nothing cleans it up by itself.
`tests/Modules/Monthly/test_typed_beside_bank.py`.

Don't unconditionally lock any of these or you'll wipe Basic-plan
stores' manual entries on every save. Don't return zeros from
`bank_pl_sums_for_month` — presence IS the lock.

`return_check_gl` is NOT in `EDITABLE_MONTHLY_FIELDS` and NOT in
the schema — the workflow is the only path that touches it. The
bank-fed columns ARE in `EDITABLE_MONTHLY_FIELDS` / the schema —
that is how the operator types them when the bank isn't feeding
them. The SPA (`EditMonthly.tsx`) fills the box of a `bank_locked`
column with the bank's figure and leaves it open.


## Daily feed — the P&L is read live

`summarize_monthly` computes every line on READ, so one day entered
in either daily book is enough for the month to show, and a day
entered or a transaction tagged after the last save shows without a
re-save. Precedence per line: the person's own figure → bank feed → daily books (2, 2b, 2c) →
the return-check workflow (for `return_check_gl`) → the stored value.

- **Pure read.** For a month nobody has saved, the summary carries
  an unsaved placeholder row that is never added to the session;
  `MonthlyRow.saved` is False and `id` is null. Nothing is
  backfilled — a month is stored only when someone saves it.
- **404 only when nothing feeds the month**: no saved row, no day in
  either book, no tagged bank row, no return-check activity.
- `GET /monthly/months` lists saved months AND months with a day in
  either book.
- The owner P&L roll-up and the admin dashboard's Monthly P&L tile
  (`pl_month`: income, expenses, net, days entered; store Admins
  only) call `summarize_monthly`, so they read the same live month.
- `MonthlyRow.days_entered` counts distinct days in either book.

## Transactions — every dollar, one row (`pl_transactions`)

On for every store since 2026-12-16 (owner): `pl_transactions` and
`bank_matching` are in `PERMANENT_FLAG_KEYS` (api/CLAUDE.md invariant
6), no switch (`ledger.pl_transactions_enabled` reads them). The
Monthly P&L is the statement ALONE (owner, 2026-12-23): no tab or list
of the month's transactions. A line's name opens the rows that line is
made of (`/monthly?year=&month=&line=<field or plc_id>`), from
`GET /monthly/{year}/{month}/transactions`, built by
`Services/ledger.py` from the same `summarize_monthly`.

- **One dollar, one row.** A bank row already on the daily book
  (booked by the bank feed, or matched to a cashier's entry) is ONE
  row — the bank row, on the daily book's day and line; the entry is
  not listed again. A `pl_*` / bank-charge tag counts on its line.
  Every other daily figure is its own row: an MSB entry, else the
  day's figure for the line (minus that day's entries, for an older
  day typed as one total), the Store daily book's day, the Services
  box fees per day, the money order charges once for the month. The
  return-check line and each typed line are one row each. A bank row
  that needs a person is `to_review`; one that is not P&L money
  (deposits, transfers, `sales_tax_paid`) is `not_in_pl`.
- **Counted rows ARE the statement.** Σ counted `amount` per line ==
  `summary.value(line)`, for every line, and the response's totals
  are the summary's. A daily figure on a line the bank speaks for
  (`bank_wins`) or that nets to zero for the month (`typed_wins`) is
  listed, not counted. `test_transactions_ledger.py` holds this for
  every source — a new source must keep it. An accepted ACH pull
  difference on a P&L line is its own counted row (`source="ach"`,
  status `ach`, `tests/Modules/Batches/test_ach_pl.py`).
- **Month-end.** With the switch on, a bank row counts in the month
  of its BOOKING day (`report_date_override`, else the posting date
  — `charges.month_clauses(by_booking_day=True)`), and a dismissed
  or void row counts nowhere. A check deposit the daily book has on
  Nov 30 that the bank posts Dec 1 is November's. Off, the bank's
  posting date as before.
- **Double-count guard.** Putting a bank row on a P&L line
  (`pl_*`, bank charge) while a daily book entry that can reach the
  bank on a P&L line (check expense / purchase / payroll) with the
  same amount, inside that kind's match window and not tied to any
  bank row, exists → 409 `maybe_in_daily_book` with up to five
  candidates (`ledger.daily_twins`). The person links it (the match
  endpoint) or sends `force: true` for different money, which is
  remembered. A bank rule stops there too (BankSync INVARIANTS "A
  rule asks first"). Off without the switch.
- Needs `monthly.read` AND `bank_sync.read`; switch off → 403
  `pl_transactions_off`. Not on the accountant route list.

## Month-end tally (`Services/tally.py`)

Owner, 2026-12-23: "a full tally of every cent out and in at the end of
the month which includes bank and cash". The Tally tab,
`GET /monthly/{year}/{month}/tally` (`monthly.read` AND
`bank_sync.read`), from January 2027 (`FIRST_MONTH`).

- **Two counts, made apart.** The money the business holds, last day
  less the evening before the month, must equal net profit less what
  was taken out. Neither is ever derived from the other.
- **Where money sits** (`places`): cash (the opening cash of the day
  AFTER, so the last day's drops and safe: the office is the store's
  own cash), bank balances (BankSync `BankDailyBalance`), what is on
  its way between them (`tally_sides.py`), checks on hold, returned
  checks owed, cash lent, less what is owed to the transfer companies
  (Batches `owed_on`) and sales tax to pay.
- **Every reason is worked out from its own rows, never from the gap.**
  What the reasons do not come to is `unexplained` and is shown. A new
  way for money to move (a daily book line, a bank tag, a P&L line)
  must get its place or its reason here: `test_tally.py` runs random
  months where everything has both sides and must come to $0.00.
- **Nothing is guessed.** No bank balance, or a company with no ACH
  calendar: `unknown`, `tallies` is null, never a $0.
- **Cash taken to the bank** is one figure a day on the daily book, so
  it is checked as a running total against the bank rows tagged
  `cash_deposited` (a tag only; it books nothing).
- `slow`: on its way for more than 5 days. Counted in `places`, so not
  in the gap, but said: the other side may never have happened.
- A month still running goes up to the last day somebody counted.
- Read only. The daily book, the bank and the P&L are never written.

## Closing a month (`Services/closing.py`)

Owner, 2026-12-23: closing locks a month that tallies; only an Admin
reopens it. `POST /monthly/{year}/{month}/close` and `/reopen`, both on
the box `month_close.update` (Admin by default, grantable), audited.

- **The figures are kept, nothing else is locked.** `MonthClose.figures`
  holds every line and store category; `summarize_monthly` answers them
  while the row exists, so the P&L, the ranges, the tax pack and the
  dashboards all show the same closed figures. A new reader of the
  month uses `summarize_monthly`; `live_summary` is for the tally and
  for `changes` only.
- **The daily book and the bank stay open** (their own locks rule them).
  What a later change would do to the P&L is listed on the page
  (`changes`) and named in the tally (`after_closing`), never counted.
- **Every write to the month's P&L answers 409 `month_closed`**
  (`_refuse_closed`): the figures, the notes, an entry's line.
- **It must tally to the cent.** A gap is refused, whatever the person
  says. A month that cannot be tallied (no bank balance, count or ACH
  calendar) closes only with `without_tally`, and says so for good:
  a store with no bank feed closes its months too.
- Not before the first tally (`FIRST_MONTH`), not while the month runs.
- A range that cuts a closed month reads its days live: a day has no
  closed figure.

## Profit split (`Services/profit_split.py`)

Owner, 2026-12-23: each store sets up its own owners and percentages,
and every month shows each one's share.

- `ProfitOwner.share_bp` is hundredths of a percent, and the list is
  saved whole (`PUT /monthly/owners`): it adds up to exactly 100%, or
  is empty. Nothing else in the P&L reads it.
- Its own box: `profit_split.read` to see the shares (the month's
  `owners` is null without it), `.update` to change them. Admin by
  default. Audited.
- An open month reads today's shares; a closed one keeps the ones it
  was closed with (`MonthClose.figures["owners"]`).
- The split is of the net profit unless the person types another
  amount, which is a calculator and never saved. The parts add up to the
  amount to the cent (`frontend/src/lib/profitSplit.ts`). It records no
  payout: money really taken is Profit distributed.

## Suggestions and "Accept" (`pl_transactions`)

Bank rows are answered in ONE place, Reconcile (owner, 2026-12-23:
"transactions that could be reviewed" on the P&L "is wrong"). A
line opened from the statement only shows what it is made of; a bank row
there links to Reconcile.

- **Bank rows**: "Last time: X · Use it" (one row, or every row shown)
  is on Reconcile: `suggested_slug` on the bank row, worked out on read
  by `Services/suggestions.py` from the store's newest tag for the same
  words, and `POST /bank/suggestions/accept` (BankSync INVARIANTS).
- **Daily entries**: `POST /monthly/{year}/{month}/transactions/accept`
  with `entry_ids` (none = every one of the month; the SPA always names
  the rows it shows) moves daily book
  entries to their suggested line. Needs `monthly.update`.

## Store categories (`pl_transactions`)

With the switch on, a store can add as many P&L categories of its
own as it likes (owner, 2026-11-27) — `Services/custom_categories.py`,
`/monthly/categories/custom`. They are not columns: each is a bank
category with the slug `plc_<id>`, and a month's figure is the signed
sum of the bank rows tagged into it (a refund lowers it), by booking
day.

- **Its half is fixed at creation.** `section` is income or expense
  and is never changed (moving it would rewrite closed months).
  `MonthlySummary.custom` carries the month's lines; `total_income` /
  `total_expenses` add them by section, and `MonthlyRow.custom_lines`
  shows them. A category with nothing this month is not listed.
- **Names are unique per store** among active ones (case and spaces
  ignored), 1–60 characters. An archived name is free; restoring
  into a clash is a 422.
- **A figure can be typed on one**, whole, instead of its rows ("The
  person's own figure"); typed on one with no rows, it gets its line.
- **Archived leaves the picker, never the books.** Its rows keep
  counting; the picker lists it as "(archived)" only for a row
  already on it.
- **Switch off: none.** Not offered, not taggable (422), not counted,
  and the list answers `enabled: false`.
- The ledger counts `plc_` rows like a `pl_*` tag (with `section`);
  the tax pack adds one column per category after the shipped lines.
- Reading needs `monthly.read`; add / rename / archive / restore
  need `monthly.update` and each writes an audit row
  (`monthly_category_*`). Another store's id is a 404.
- **Sub-categories** (owner, 2026-12-16/18; Setup → Categories,
  `/account/categories`): `parent` is the built-in line's field
  ("money_order_rent") or a top-level store category's `plc_<id>`.
  Two levels only (a sub-category is never a parent; 422), the half
  is ALWAYS the parent's (whatever `section` says), and an archived
  parent takes no new one. **A sub-category still counts as its own
  line** (`custom_lines` with `parent` / `parent_name`): grouping it
  under its parent is display only, so `total_income` /
  `total_expenses` are exactly what they were and the P&L tallies to
  the cent. The P&L shows the parent added up, opening with the kit
  caret to each sub-category and the parent's own "other". The bank
  picker names it "Parent › Child".
- **A built-in line is hidden, never deleted**
  (`MonthlyLineLabel.hidden_at`, `PUT /monthly/labels` `hidden`,
  audited `monthly_lines_hidden`): it leaves the bank and entry
  pickers unless rows are already on it; months with money on it still
  show it. Renaming or resetting the name keeps it hidden. An unnamed
  blank slot (`other_expense_*`) is not listed on Setup → Categories:
  a store adds its own category instead.

## Starting categories (owner, 2026-12-18)

The superadmin keeps one starting list of P&L categories per kind of
business (`msb_category_template`, `Services/starter_categories.py`,
System → Starting categories, staff area `sa_category_templates`,
audited `*_category_template`). Kinds: `msb`, `cstore`, `gas_station`,
`grocery`. A template's `parent` is "" (top level), a built-in line's
field, or another template's name in the same list (two levels; a
sub-category takes its parent's half).

- **A store takes one or more lists** (Setup → Categories, "Add
  starting categories", `POST /monthly/categories/starter`,
  `monthly.update`, audited `monthly_category_starter`): owner Q21, a
  c-store can also do money services. The union by name (case and
  spaces ignored); a name the store already has is skipped, so a second
  press adds nothing; sub-categories go under the built-in line or the
  store's category of that name.
- **What a store got is its own.** Editing or deleting a template
  changes no store.
- **Every store starts with them** (owner, 2026-12-23): a new store is
  given `msb` and its own kind's list (`give_starting_lists`, sign-up
  and the superadmin's Add store), and `c8f2a6d4b9e1` gave them to
  every store there was, skipping each name a store had, archived ones
  too, and the old shipped name of the same thing.
- The first lists are seeded by `d8b4f2a6c1e3` and take the owner's
  approved names in `c8f2a6d4b9e1`.

## Which built-in lines are offered, and groups (owner, 2026-12-23)

- **`OFFERED_ONLY_IN_USE`** (`labels.py`; `onlyInUse` in
  `api/monthly.ts`, keep both the same): the blank slots
  (`other_income_*`, `other_expense_*`) and `RETIRED_FIELDS` (the three
  in-commission lines and `return_check_hold_fees`). They leave the edit
  form, Setup → Categories and the pickers, and show only where a store
  named one or has money on it. Columns stay; no figure is dropped.
- **Groups only change how the P&L reads** (`GROUPS` in
  `api/monthly.ts`): Store sales, Purchases, Payroll, Service costs and
  Other expenses (the daily book's cash and check expenses nobody put on
  a category). Two or more lines with a figure read as one row opened
  with the caret; totals come from the server and never from a group.

## Daily entries on another line (`pl_transactions`)

A cash / check expense or purchase entry
(`entry_categories.MOVABLE_LINES`; payroll stays on payroll) can be
put on another EXPENSE line: a `pl_*` expense column or an expense
store category (`DailyLineItem.pl_category`, `PUT
/monthly/entries/{id}/category`). The daily book does not change —
same money, same day, same drawer — so it may be done on a locked
day.

- **One move, worked out live.** `entry_moves` +
  `apply_moves` take the entry off its kind's line (`daily.derived`)
  and put it on the target, inside `summarize_monthly`.
  `update_monthly` asks the same question, only to know which lines
  something else speaks for ("Typed beside the bank").
- **On a `pl_*` column** it adds to the bank's sum when the bank
  feeds that column (`bank_locked`), else the moved entries speak for
  the line alone (`daily_fed`; a typed value stops counting, the way
  the daily book wins over typing). **On a store category** it adds
  to the category's bank sum (`custom_lines`; `in_use` counts it).
- **The ledger follows it.** The entry row — or the bank row booked
  from it — counts on the target line, `entry_id` / `entry_category`
  on the row; the add-up rule holds (`test_pl_entry_categories.py`).
- **Suggestions**: an entry still on its own line gets the line the
  store gave its newest entry of the same kind with the same note
  words (`history_suggestions`). "Accept" takes `entry_ids`; "Accept
  all" moves entries only for someone with `monthly.update`.
- A stored category that no longer means anything (an income line,
  a deleted category) is ignored: the entry stays on its own line.
- Needs `monthly.update` and the switch; switch off, nothing moves
  whatever is stored. Another store's entry is a 404, a payroll or
  other kind or a line the store cannot pick a 422. Audited
  (`monthly_entry_category`, before → after).

## Any date range — the Period P&L lives here

The Monthly P&L page reads any days (owner, 2026-11-27: the Period
P&L merged into it; `GET /monthly/range?from=&to=`,
`Services/range.py`). The old `/reports/period-pl` API, CSV and card
are gone; the SPA's old links open `/monthly?from=&to=`.

- **One whole month is the month's own page** (Edit, each line's rows).
  Any other range is read-only.
- **A month inside the range counts whole**, exactly as its page reads
  it (`summarize_monthly`, typed lines included).
- **A month the range cuts counts what has a day**: the Transactions
  ledger's counted rows dated inside the range (daily books, bank rows
  by booking day, moved entries, store categories), the returned-check
  activity of those days (`period_aggregates`, same rule as the
  month) and the money order charges of those days. A typed line has
  no day, so it is left out and listed in `left_out` (a person's own
  figure over a line that fills itself too); the page says so.
- Money transfer fees are never income here either (the old Period
  P&L counted them — the reason it went).
- `monthly.read` (accountants too); at most `range.MAX_DAYS` days.

## The 422 trap — explicit DO-NOT-WRITE list

A person's figure for ANY line goes in `figures`. Any code that
constructs the monthly-P&L PUT body MUST NOT include these as plain
fields, or the request 422s:

- `cash_purchases` (Category 2 — daily-derived)
- `check_purchases` (Category 2 — daily-derived)
- `cash_expenses` (Category 2 — daily-derived)
- `check_expenses` (Category 2 — daily-derived)
- `cash_payroll` (Category 2 — daily-derived)
- `check_payroll` (Category 2 — daily-derived)
- `check_cashing_fees` (Category 2 — daily-derived)
- `return_check_gl` (Category 3 — return-check workflow)
- `bank_charges_210` (legacy split, no longer rendered)
- `bank_charges_230` (legacy split, no longer rendered)

Plus the database-managed fields (`id`, `store_id`, `year`,
`month`, `updated_at`) and the computed properties
(`total_income`, `total_expenses`, `net_profit`).

`bank_charges_total` IS allowed in the PUT — but the server leaves
the plain value out when bank-sync data is present (see Category 3
above).


## Math invariants — characterization

`MonthlySummary.total_income` (computed in
`api/Modules/Monthly/Services/monthly.py`):

```
total_income = taxable_sales + non_taxable
             + bill_payment_charge + phone_recargas + boost_mobile  # never the daily fees
             + check_cashing_fees + return_check_hold_fees
             + rebates_commissions + mt_commission_in_bank
             + other_income_1 + other_income_2 + other_income_3
             + over_short                     # an over adds, a short subtracts
             + money_order_fees                          # 2c, live
```

`MonthlySummary.total_expenses`:

```
total_expenses = cash_purchases + check_purchases
               + cash_expenses + check_expenses + cash_payroll
               + check_payroll
               + bank_charges_total + credit_card_fees
               + money_order_rent + emaginenet_tech
               + irs_payroll_tax + texas_workforce + other_taxes
               + accounting_charges + return_check_gl
               + other_expense_1 + other_expense_2 + other_expense_3
               + other_expense_4 + other_expense_5
```

`MonthlySummary.net_profit`:

```
net_profit = total_income - total_expenses
```

`MonthlySummary.taken_out` (`BELOW_NET_FIELDS`), in neither total:

```
taken_out = borrowed_money_return + profit_distributed
```

**Note**: `borrowed_money_return` and `profit_distributed` are money
taken out, not expenses (owner, 2026-12-23; they sat in the expense
bucket before, for every month). The page shows them under "Taken out"
as net profit less them = left in the business; they hold no
sub-categories. `over_short` is INCOME
(owner's rule, 2026-10-21: a store always runs over, and an over is
its money), fed from the daily book (2b). Before that date it sat in
the expense bucket; the owner P&L roll-up now shows
`net = revenue + over_short − purchases − expenses`.

The legacy `MonthlyFinancial.total_revenue` / `total_purchases` /
`total_expenses` / `net_income` `@property`s on the model use a
DIFFERENT bucketing (purchases as their own line; `bank_charges_210`
+ `bank_charges_230` instead of `bank_charges_total`; `over_short`
ADDED to net_income, which now agrees with the DTO). These properties are
preserved for the old Jinja template + the BI report; the React
SPA reads the `MonthlySummary` shape above. **If you touch one, the
other still has consumers.**


## Auto-derive contract — "trust the ledger, never the stored value"

The order of operations in `update_monthly` is:

1. Work out which lines something else speaks for this month: the bank
   feed (`bank_fed_fields`), the daily books (`daily_feed_for_month`),
   moved entries.
2. Store the plain typed fields (`TYPED_COLUMNS`) of the lines nothing
   speaks for. A value sent for a spoken line is left out; one sent
   for a line that holds the person's own figure changes that figure.
3. Save `figures` (`save_figures`): "The person's own figure".
4. Store every Category 2 field from the daily books (when the month
   has a day in either book) and `return_check_gl` from the workflow.
5. Set `notes` + `updated_at`.

This means:

- A line nobody typed over always reflects the **current** state of the
  underlying ledger — not whatever was stored last time.
- A typed column holds only what a person typed ("Typed beside the
  bank").
- A blank PUT (`{"notes": ""}`) re-rolls step 4 without touching any
  figure a person typed.


## Audit invariants

Every monthly save (`PUT /monthly/{year}/{month}`) writes one
operator audit row (`update_monthly`, target `YYYY-MM`) through
`audit_operator`, in the same transaction as the write. It logs
the operator + the comma-separated list of fields they sent, NOT
the dollar amounts (the P&L numbers are sensitive). Renaming lines
(`PUT /monthly/labels`) audits the same way.


## Cross-module dependencies

The monthly P&L reads from:

- **DailyBook** (`api/Modules/DailyBook/`) and **StoreBook**
  (`api/Modules/StoreBook/`): Categories 2, 2b and 2c, summed live
  by `Services/daily_feed.py`. Editing a daily row changes the P&L
  on its next read.
- **BankSync** (`api/Modules/BankSync/`): `bank_charges_total` =
  `Σ BankTransaction WHERE category_slug LIKE 'bank_charge%'` for
  the month (legacy `bank_charge` slug + every per-account slug);
  every other bank-fed column = the signed sum of rows tagged with
  its `pl_*` slug (`BANK_PL_CATEGORIES`). Adding a bank-fed line
  is one row in that map — the column must already be in
  `EDITABLE_MONTHLY_FIELDS` and `INCOME_FIELDS` / `EXPENSE_FIELDS`.
  See `BankSync/INVARIANTS.md`.
- **Readers of the live summary**: the owner P&L roll-up, the admin
  dashboard's month net and the tax pack's `monthly_pl_<year>.csv`
  (`Admin/Services/tax_pack.py`) all call `summarize_monthly`, so
  they match the page line for line. Never read the stored
  `MonthlyFinancial` row for a figure a person sees.
- **ReturnChecks** (via `api/Modules/Owners/Services/`):
  `return_check_gl` = `-(period_aggregates['net_gl'])` for the
  month, where `net_gl` = fees collected − write-offs (see
  "Returned check gain/loss"). The sign flip converts the
  owner-dashboard convention (positive = gain) to the P&L convention
  (positive = expense / loss).

The monthly P&L feeds:

- **Reports** (`api/Modules/Reports/`): per-store + platform-wide
  monthly roll-ups, CSV / Excel exports. Schema changes here
  propagate via the registry — but if you rename a field, the
  CSV column header drifts too.
- **Superadmin BI** (`api/Modules/Superadmin/`): aggregated
  cross-store totals.

**Net rule**: never make monthly fields depend on each other in
custom server-side logic. If A depends on B, model that dependency
via the daily-ledger / bank-charge / return-check feed — don't fan
it out across the codebase.


## What's safe to change

Things that are safe:

- Adding a new operator-editable field: add the column to the
  model, add an Alembic migration, append to
  `EDITABLE_MONTHLY_FIELDS`, append to `MonthlyUpdateRequest`,
  append to `MonthlyRow`, append to the form's editable map in
  `frontend/src/routes/EditMonthly.tsx`. Add the field to the
  matching income or expense field list in
  `Services/monthly.py` (`INCOME_FIELDS` / `EXPENSE_FIELDS`) if it
  should flow into the totals.
- Feeding another P&L line from the daily books: one entry in
  `DAILY_DERIVED_FIELDS` / `DAILY_FED_FIELDS` (an existing column)
  or `DAILY_EXTRA_INCOME` (a live line with no column, plus a field
  on `MonthlyRow`) in `Services/daily_feed.py`, and a case in
  `test_daily_feed.py`. The live read and the save both pick it up.
- Adding a new built-in bank-charge rule: it auto-flows into
  `bank_charges_total` via the `bank_charge%` prefix match. No
  monthly-side change needed unless you want a separately-displayed
  line.
- UI changes that don't touch the field set (layout, tooltips,
  animations).
- Tests pinned to existing behavior.

Things that need a design discussion FIRST:

- Changing the `total_income` / `total_expenses` / `net_profit`
  formulas.
- Adding cross-field validation (e.g. "over_short can't exceed
  $X") — these have a way of being wrong in production.
- Reordering the steps in `update_monthly` (the order matters —
  see "Auto-derive contract" above).
- Locking any box because something fills it (owner, 2026-12-22), or
  letting an automatic figure win over one a person saved.
- Renaming or removing any existing column — historical rows
  depend on the names being stable across the read path.
- Adding audit coverage (mirror the DailyBook pattern — don't
  invent a new one).
- Moving `over_short` back to expenses, `borrowed_money_return` /
  `profit_distributed` back into them, or the daily book's bill pay and
  top-up fees back into income, without
  coordinating with the owner P&L roll-up, the legacy
  `MonthlyFinancial.net_income` @property and the BI report.


## Test surface

`tests/Modules/Monthly/` + `tests/test_monthly_locked_fields.py`
cover:

- `test_monthly_controllers.py` — every GET / PUT route, including
  the 404 on missing months, the 403 on non-admin / superadmin,
  the 422 on bad month + tampered fields.
- `test_monthly_locked_fields.py` — the daily-derived auto-fill
  contract, the 422 on tampered locked fields, the
  resave-refresh-from-ledger guarantee.
- `test_monthly_invariants.py` — parametrized 422-trap sweep over
  every read-only field + bedrock formula characterization.
- `test_daily_feed.py` — the live daily feed: one day is enough,
  entries after a save show without a re-save, both books and the
  Services box fees, typed-vs-daily-vs-bank precedence, old saved
  months untouched, access and store isolation.

Before changing this module, run:

```bash
pytest tests/Modules/Monthly/ tests/test_monthly_locked_fields.py -v
```

If any test fails, you've broken an invariant. Either:
1. Your change is wrong — fix it.
2. The invariant has genuinely changed — update the test AND this
   document AND open a PR that's explicit about the contract
   change.
