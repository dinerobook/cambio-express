# StoreBook — the store daily book (Retail)

> Loaded automatically when Claude reads a file in this folder. The
> SPA side is `frontend/src/routes/StoreBookDay.tsx`,
> `frontend/src/routes/StoreBookMonth.tsx`,
> `frontend/src/routes/StoreBookAccounts.tsx` and
> `frontend/src/api/storebook.ts`.

On screen the page is named **Daily book** (owner, 2026-11-23: "store
hata do, sirf daily book"); the MSB group's book stays "MSB daily
book", so the two never share a name. In code, comments and these
notes "store daily book" still means this Retail page.

One row per store per day (`retail_store_daily_entry`), three columns
that balance: In, Out, Deposit & Balance (owner, 2026-12-15: named like
Modisoft; until then Sales and Tenders, and the code keeps the keys
`sales` / `tenders`). Over/short is Out minus In. Money is integer cents.

## The sheet
- **Over / short always shows, green (over or even) or red (short)**,
  in every calendar day that has a sheet and on the day page, whatever
  the person left out (owner, 2026-12-24, replacing the "no closing
  cash, no red" of 2026-12-22): a missing figure is theirs to type. The
  day page still says "Closing Cash not typed yet" under it. The
  Retail P&L still counts no loss on a day with no closing cash.
- **Only the register's own lines are built in** (owner, 2026-12-10:
  "bs wahi rehne do jo built in gilbarco se ati ha"): Taxable, Non
  Tax, Sales Tax, Fuel, Cards, Gas POS Cards, Cash Purchases,
  plus Opening Balance and Closing Cash, which are always on
  (`ALWAYS_ON_FIELDS`). The register's other day close figures (pay-ins,
  safe loan, refunds, discounts, store coupons, safe drop) start off
  (`DEFAULT_OFF_FIELDS`), and so do House Account, EBT and Loyalty
  Rewards (2026-12-17). These three are
  on while a payment type number is on them, so EBT is in every store
  the register fills (`lines._starts_off`). Refunds, discounts and store
  coupons are already taken off Taxable / Non Tax, so they are shown
  and never added into a total (`NOT_IN_TOTAL_FIELDS`, `in_total`
  false). Everything else (lottery, money orders, deposits...) is a
  line of the store's own. The 45 lines the sheet had before are gone,
  their columns too (`c3f9e1b7d5a2`). Every line is one money box. The
  gallons box beside Fuel and the month page's Total gallons went on
  2026-12-28 (owner, "Haan, hata do"): gallons are typed and read on the
  Fuel book, by grade (`fuel_book`, on in every Retail store); a store
  that has it switched off keeps no gallons. Days filled before keep theirs in
  the table (`RETIRED_COUNT_FIELDS`, `BACKLOG.md`), and their register
  figure in thousandths among the originals: read originals through
  `money_originals`, or it would pass for cents. Deposit & Balance has no
  built-in line: the day page
  shows that column only with a line of the store's own in it.
- `FIELD_GROUPS` (Models) is the one list of built-in lines: it drives
  the page layout, the API and the totals. A store's own lines and the
  ones it hid are layered on top per store (below); read the layout
  through `Services.lines.layout_for`, money through `get_cents` /
  `set_cents`, never `getattr(entry, f"{key}_cents")` on a key that may
  be `line:<id>`. A new line is a column, an
  entry there, a migration and its `sb.<key>` words in English and
  Spanish. `tests/Modules/StoreBook/test_migration_matches_model.py`
  adds up the lines of every revision; list a new revision in `_LATER`.
- Every money line is added into its column once, except the lines
  kept out of the total.
- A locked day refuses every edit a person makes (409).
- **Looking at a day saves nothing** (invariant 17; 2026-12-17: the
  GET used to create the row, so stepping through future days put
  $0.00 days on the month calendar). `GET /storebook/{day}` reads
  through `entry_for_reading` (the stored row, or an empty one built in
  memory and never added to the session); the first write (PATCH,
  lock, restore, the register pull) makes the row with
  `get_or_create_entry`. A reader of the day must work on such an
  unsaved entry (no id, empty lists, money columns None = 0).

## No Registers section on the day
The day page used to end with a "Registers" section: one row per
register (from booked transactions or keyed by hand), with the counted
drawer cash and that drawer's over/short. The owner had it removed
(2026-11-23), and the dashboard's "Drawer over / short" tile with it,
since nobody can count a drawer any more.

- Booking a day's transactions still writes `retail_register_close` rows
  (`commit_business_day`): the dashboard's sales, the department
  reports and the accountant's journal export read them. Only the
  screen is gone.
- There is no register import page any more (owner, 2026-12-16): every
  file comes from DineroBook Manager and a day books itself; a late
  file re-books its day (`PosImport/Services/agent.py`). The store
  computer is connected on Account → Devices.
- Nobody types, reads or deletes a register close: those routes went
  2026-12-25 and 2026-12-30.

## The register's day close on the sheet
`api/Modules/StoreBook/Services/register_day.py`. Opt-in per store:
flag `register_day_book`, off by default. Read the module's docstring
before changing it; the short version:

- **Which day a register close belongs to** (owner, 2026-12-15).
  Passport's BusinessDate is the date a period BEGAN, so an 11:59 PM
  store files almost all of the 6th under the 5th, and a skipped close
  can put two different days under one BusinessDate. Every movement
  row carries `book_date` (`PosImport.Models.book_date_for`: the date
  of the period's midpoint; BusinessDate when there is no real end),
  set on insert, backfilled by migration `d3a7f1c9b2e4`. The Daily
  book, the Fuel book, the chart of accounts' last close and the
  payment / department bells read by `book_date`
  (`day_report_rows`, always by `book_date`). Two closes on
  one book day are added together and the day page says so
  (`period_count`). **Only day close reports are read**
  (`movement_ingest.is_day_report`: `PrimaryReportPeriod` 2 and
  `SecondaryReportPeriod` 0). A Shift Close repeats part of the same
  day with a secondary period above 0; adding it would count the sales
  twice, so it is kept as a file and never read into a day. A day with
  Shift Closes and no Store Close stays empty with `problem="shifts"`
  (`has_data` false), and the page says so: the day is still open, or
  Passport's Documents tab has only the Shift Close column ticked.
- **One date for a register day** (owner, 2026-12-16, "ek din ki ek
  date"). Every transaction takes its register day's date, its
  `reporting_date` (`PosImport/Services/reporting_date.py`): the
  `book_date` of the day close period that holds it, or a provisional
  date until that report arrives. The Dashboard
  (register closes, hourly, department and store sales) and Store
  reports → Item movement read it, so they show a day where the Daily
  book does; Retail → Transactions lists each one under its own date and
  time (`api/Modules/PosImport/CLAUDE.md`). `RegisterClose.report_date`, `HourlySale.report_date` and
  `PosItemDaySale.business_date` hold that date; a transaction keeps
  Passport's `business_date` only as its booking link. A page that
  lists or sums register data never files it under BusinessDate.
  The hourly chart runs in time order across the register day:
  `HourlySale.hour` is the hour counted from the shown date's midnight
  (`reporting_date.hour_slot`: -1 = 11 PM the night before, 24 =
  midnight after), so a day crossing midnight never adds two nights'
  11 PM together; the Dashboard sends the `slots` and labels a slot on
  another date, or a repeated hour, with its date (`hourSlotLabels`).
- `register_day()` only reads PosImport's movement tables (the
  business-day reports) and the store's departments. `GET
  /storebook/{day}` reports it as `register_day` and writes nothing.
- **An empty box takes the register's figure, a number typed by hand
  stays, also when it differs** (owner, 2026-12-24: "koi field khali ho
  toh register ki value lo; hath se jo dali hai toh hath wali hi lena").
  `apply_import` fills an empty box, follows a box it filled itself, and
  otherwise only records the register's figure as the line's original
  (`retail_store_daily_entry_original`).
  - A box a person empties gets the figure back at once: the page sends
    `null` for an empty box. A 0 is a typed number: sent as 0, kept in
    `StoreDailyEntry.typed_zeros` and shown as 0.00. Never treat a
    stored 0 as empty without asking `typed_zeros`.
  - **Cash Purchases hears two** (owner, 2026-12-29): the register's paid
    out and the vendors' invoices paid from the register's cash are the
    same money, so the box takes the larger and never the two added
    (`Services/cash_purchases.py`; every case in `SCENARIOS.md`). The
    column `typed_zeros` notes that a person typed a number there
    (`typed_boxes`), and nothing else makes it theirs: every other box
    follows, also after the day was locked or the line was off. A store
    that switched the line off gets nothing put on it. **What a day comes
    to is `cash_days`**: the Retail P&L reads that, never the box, so an
    invoice paid on a locked day still counts once.
  - **Every write takes the day through `entry_to_change`** (or
    `get_or_create_entry`, which does): the sheet is held until the
    commit, so a person, the register and an invoice on one day wait
    for each other.
  - **Nobody has to open the day.** `take_register_days` fills it when
    the last of its day reports arrives (`PosImport` `fill_daily_book`),
    and when a first answer frees days that waited (a register number put
    on a department, the first In / Out or ready-made line, a payment
    number placed; the newest 31 days). Who waited is
    `waiting_departments` (`department_places`): a department whose type
    has no line yet has no `waiting` row, so never look for the row. So
    one typed box never hides a day's sales on the Dashboard or the
    Retail P&L. Audited: "Register" when a file arrived, the person when
    their answer did it (`fill_for_person`). A locked day, one before
    the switch-on date and one not ready are left.
  - `POST /storebook/{day}/register` (`pull_register_day`) is the same by
    hand: when a day opens with `register_day.pending`, and from Refresh.
    A person asked, so a locked day is refused.
- Each department goes where the chart of accounts says (below):
  the store's own choice, else its TYPE (Setup → Departments).
  Never a department number. Taxable and non taxable come from the
  tax report for every department left as merchandise.
- All or nothing: a department number that is not set up, a missing
  report or a tax split that goes negative leaves the day unfilled
  with `problem` set. Never guess a line.
- Payment types arrive as numbers with no names, and the numbers are
  each store's own Passport setup (Tender maint.; NAXML's Method-of-
  Payment table), never a fixed list: only the journal's tender NAMES
  are standard. Six usual numbers are set up in every store and the
  store says what any other is (below); a number
  with no place is reported in `unplaced`. Closing Cash is what a
  person counted and is never filled.
- The register's other figures (`REGISTER_EXTRAS`: one MSM row each)
  go on their line as a plus amount, only while the line is on. **A
  built-in line the store switched off is never filled**
  (`lines.off_lines`). Only safe loan, refunds and discounts had a
  figure on the three days checked; the rest are read from the tag
  names, unproven.
- **Under each box the register fills, its figure** (owner,
  2026-12-11: no second column): `register_day.lines`
  (`register_lines`, the same rules as `register_day`) names those
  lines, and each shows the register's figure, 0.00 when it sent
  nothing; every other line shows nothing under its box, and a day it
  sent but could not fill (`problem`) shows none: 0.00 would be untrue. The fuel book
  shows 0 under its sold boxes the same way.
- **Days before the switch stay as they were** (owner, 2026-12-16,
  P16 part 2, "haan theek hai"). `retail_store_register_book_start`
  (`StoreRegisterBookStart`) holds the store day `register_day_book`
  was FIRST switched on: the superadmin's switch writes it
  (`record_register_start`, in the audited PUT
  `/feature-flags/register_day_book/stores/{id}`); off and on again
  keeps the first date; migration `f2b8d4a6c9e1` dated the stores
  already on by their stored switch (store time). A day before it is a
  store without the feed (`register_day_open`): no `register_day`, no
  originals in the answer (so no figure, no red, no Use), the pull and
  restore routes refuse it (409), the month calendar gives it no ✓ /
  ✗. No row while the flag is on = no limit.
- The figures were checked to the cent on three days of ONE store.
  Check a second store against its current back office before
  switching the flag on widely (`BACKLOG.md`).

## The day's transactions beside the day close
`Services/day_transactions.py` (owner, 2026-12-16). Read from
PosImport's transactions by REPORTING date (`counts_toward_sales`,
normal lines and tenders only), shown with `register_day` (so only with
the feed on and from the switch-on day), never written onto the sheet
and never in a total.

- **S4 — ✓ / ✗ on the month calendar** (`sales_checks`): the pre-tax
  sales of the day's transactions (`net − tax`) beside the day close's
  own sales figure, MSM `totalizer / sales / sales`
  (`accounts.totalizer_sales_cents`, the figure `mcm_reports_net`
  trusts). Equal to the cent = ✓, else ✗; a day missing either side
  gets no mark. A separate mark (symbol + word, both totals on hover),
  the over / short pill unchanged; the day page says the same sentence
  in its register strip. No bell. Never checked on one real store
  with both files (no sample site has both).
- **P5 — card brands** (`card_brands`): a card tender's brand is only
  in the journal (`card_brand`, from ProviderID); MSM has numbers. The
  inside card tenders open under Cards, the pay-at-the-pump ones
  (`outside*`) under Gas POS Cards, so each list is compared with the
  line its money is on (all of them under Cards would always "differ"
  by the pump total). `brand_of` gives one name per brand (MASTERCARD /
  MC → Mastercard, WEX FLEET → Fleet: WEX, a debit tender with no
  brand → Debit); a name it does not know (CHEVRON/GE, P97, CT ACCESS)
  shows as sent. `difference_cents` = brands − the register's figure
  for the line, shown as a last row when not 0.
- **P8 — Chevron Rewards owed back** (`chevron_rewards_cents`): the
  line promotions with reason `loyaltyDiscount`, as a plus figure,
  shown at the end of Out in no total. Chevron pays it back; whether as
  a minus on the jobber's statement or a bank deposit the owner will
  say (P8b), so it is connected to no fuel payment and no bank line.

## Saving a day, box by box
`frontend/src/routes/StoreBookDay.tsx`: only the boxes a person changed
are sent. A box the server refuses (4xx) waits for its own row and holds
back no other; a save that never arrived goes again with the next one.
Lock saves what is typed first and does not lock a day it could not
save. **Saves go one after another** (`useInTurn`, the Fuel book too): a
slower answer never puts an older sheet back. Leaving a day with a figure
not saved tries once more, then asks (`useUnsavedGuard`); "Saved" shows
only when nothing waits. A day somebody locked meanwhile (409) is read
again. A built-in line the register fills asks before it is switched off.

## The chart of accounts
`Services/accounts.py`, table `retail_store_book_account`, page
`/account/chart-of-accounts` (sidebar: Setup, beside Departments since
2026-12-01; the old `/store-book/accounts` redirects). The owner asked
for it on 2026-11-28 (Modisoft calls its own such page "COA"); its UI is
ours, not a copy. Four tabs, each there only for who may use it:
Departments and Payment types with `register_day_book` on and
`chart_of_accounts.update`; Custom fields in every Retail store with
`custom_fields.update` (below); Expense categories in every Retail store
with `expense_categories.update` or `.delete` (the names an expense or a
bank row can have: RetailPL CLAUDE.md). With none of them the page is
not in the sidebar.

- **One rule, the page's promise:** a line is the sum of everything
  put on it, each with its own plus or minus. Two departments on
  Taxable with a plus, 500.00 and 300.00, make 800.00.
- A department goes to a daily book line (`TARGET_LINES`: the Sales
  and Tenders columns, never Opening Balance, Closing Cash or a line
  kept out of the total), to `merchandise` (its sales stay in the tax report split) or
  to `none` (on no line; the day lists it).
- **A person only says In, Out or Don't show** (owner, 2026-12-24: "bs
  in mein dalna ha ya out mein ya nahi dalna"): never a list of lines.
  One already on another line (its type's, a built-in one) keeps it and
  reads as In or Out by that line's column, its name under the figure.
  Nobody is asked for a plus or minus: In adds, Out subtracts (the
  route still takes `effect`).
  **"Don't show" never takes store goods out of the money:** a
  department whose type goes to the split stays `merchandise`, whatever
  is sent or stored (`_own_place`); a beer on `none` took its sale out
  of Taxable.
- **No row = the department follows its type** (`default_target`):
  the type's `book_line` (a hidden rule row, below) says
  where: `merchandise` = the tax report split, a built-in line's key
  (fuel starts on `fuel_amount`), or NULL = **the store's own line for
  that type** (`Services/type_lines.py`, `StoreBookLine.type_key`).
  Nothing in code is keyed on a type's name any more (`type_places`;
  `TYPE_LINES` is only the starting list, migration `e8b1c4d7a2f5`).
  The table holds only what a store changed; a choice equal to the
  type is stored as no row. Never fill the table with defaults.
- **A person makes every line** (owner, 2026-12-22: "built in jo
  gilbarco mein ha woh dikhaye, baki jo human ko banana ha woh human
  khud banayega gilbarco mein phir apni web app mein"; it replaces the
  first department of a type making its line). Saving a department
  makes nothing by itself. Three ways to a line, each asked for (a
  fourth is "Import default departments", which puts each on In or Out
  the way 1 does, for a person who holds the Chart of accounts box while
  the register feed is on: `DayClose/Services/default_departments.py`,
  cases in `DayClose/SCENARIOS.md`):
  1. **In** or **Out** on the Chart of accounts → Departments
     (`Services/department_line.py`: `in` / `out` on
     `PUT /storebook/accounts`): a line with the department's own name
     in Sales or Tenders, made by that Save. One it is on alone, or one
     of that name there, is used ("Scratch 5" is not Scratch's); a change
     of mind moves its empty line across (`_side_line`). "Don't show" is `none`; the route still takes a line's key.
     The department renamed, its line takes the new name (`follow_name`;
     owner, 2026-12-29), not one somebody gave another name or shares;
  2. Chart of accounts → Custom fields → Add field: a name of its own;
  3. the same popup's ready-made names (below).
  A department with no line stays off the sheet; the day and the
  page's steps say so. One line per type
  per store (`type_key`), in Sales or Tenders by the type's `book_side`;
  a line in Tenders subtracts (money
  paid out arrives as a minus amount). A line made already stays where
  it is when the type's side changes. A type's line that nothing uses
  goes with its last department only when the app had made it itself
  (`delete_unused_made_line`).
- **Every name starts each word with a capital** (owner, 2026-12-31):
  a field, a payment type and its line, a starting field, an expense
  name and a department are saved through `capital_words`
  (`api/Core/Names.py`). Names are compared without their capitals
  everywhere, so it joins and splits nothing.
- **A new department waits** (owner, 2026-12-23: which departments show
  on the Daily book is the store's choice, "aur yeh cheez chart of
  account mein hongi k in mein dalna ha k out mein"). What the register
  has a place for shows by itself: merchandise in the tax report's
  split, gas on Fuel. Every other new department, or one whose type
  changed, gets a row with line `waiting` (`wait_for_person`), counts as
  `none` in the figures, and the Chart of accounts lists it first with
  **In / Out / Don't show**. The department's form never asks it: the
  Departments page only shows the place and links there. Departments
  saved before keep their line; nothing is moved.
- **Five types** (owner, 2026-12-23): Merchandise, Lottery, Service,
  Fuel, Misc (Other Income) are the `DepartmentTypeGroup` rows, and the
  only thing a person picks. The `DepartmentType` rows behind them are
  the accounting rules (a money order is owed, its fee is income): never
  shown, worked out by `kind_for` (`DayClose/Services/
  department_guess.py`) from the type, the Negative department tick,
  the share kept and the name.
  - **A saved department keeps its row** while its answers allow it: a
    save that changes nothing, a new name or a new percent never takes
    it off its line. Another type makes one that followed its type
    wait; goods and gas then show by themselves whatever was chosen
    before; a line the new answer does not fit is asked again. When what it
    earns changes (a fee that is only a percent now), `kind_changed`
    turns its own empty line; a line with figures keeps its category for
    its days, so the department waits for a new In or Out.
  - Each type has its own box: Merchandise **Taxable / Non Taxable**;
    Lottery and Service **Your Commission (%)**; Fuel and Misc none. A
    negative department has no commission.
  - `GET /dayclose/departments/suggest` says what a name looks like
    (type, tick, percent: lottery 5, a fee 100, a money order 0). The
    form warns by name when the person picks another ("MONEY TRANSFER
    FEE" under Misc); **the person decides**. A name that leaves a doubt
    (phone card, gift card, ATM, MO, WU) says nothing.
  - One paid-out department may serve both lottery games.
  - `commission_rate` is the department's own: 1 = a fee, all income;
    0 = handed on, none of it. The whole sale goes on the Daily book,
    only the percent on the Retail P&L. The type's rate (5) is only
    what a NEW lottery department starts with.
  - **A changed percent counts from a day** (`commission_since`, today
    unless said; `DepartmentCommission`, `commission_dates.py`): the
    days before keep the old one, so an old month never moves.
  - `needs` (`department_status.py`): `kind` (never answered, and the
    name doubts it or says something else) or `commission` (nobody said
    the percent). An answer given is never asked again (`answered`).
    `wrong_way` flags one the register keeps sending the other way.
  - The form has the fields of Gilbarco's Department Maintenance
    (Passport manual, p. 14-25) and no other (owner, 2026-12-23: "sirf
    gilbarco wali field rakho"): number, name, tax, age, food
    stampable, discountable, negative, product code, department key,
    coupon key, till report; plus our type, the commission and, beside
    Taxable, the sales tax percent (`tax_rate`, may stay empty; no
    figure reads it: the day's tax is the register's). Track
    inventory, margin, ring limits, sub-department... are gone. A new
    field needs Gilbarco's screen or the owner's word.
  - A line of the store's own that never held money takes the category
    of the type put on it (`fit_category`), so tickets never read as
    store sales; one that did is named on the P&L instead.
  - No page changes the types (the superadmin's Department types page,
    its routes and staff box went, owner 2026-12-23: "zarurat nahi toh
    hata do"). A new type or word is a migration plus `DEFAULT_*` in
    `DayClose/Models`.
- **A negative department** (`is_negative_sales`) is what Gilbarco
  calls one that pays money out: lottery paid out, a check cashed, a
  coupon, a bottle return. The tick only records what the register's
  setup does; the minus amount comes from the register, and In or Out
  is still said on the Chart of accounts. One saved before with a
  type's **payout line** (`type_key` `<type>:out`) keeps it.
- `effect` is +1 or -1. A paid-out department arrives as a minus
  amount; subtracting it leaves the positive figure its line holds,
  which is why a line in Out starts on -1.
- **Merchandise is not a sum of departments by default.** One
  department (Drinks, Grocery) sells taxed and untaxed items: on a
  real day no set of whole departments adds up to the tax report's
  non-taxable figure. A department put on Taxable or Non Tax by hand
  is taken out of the tax report's total first and then added to the
  line, so the Sales column still equals what the register sold. Only
  a store with no `merchandise` department left gets plain sums
  (`splits_by_tax_report`).
- A department's figure is its NET sale, after discounts, promotions
  and refunds (`department_amounts` / `department_net_cents`, the one
  copy: the Daily book, the chart's latest close
  and the missing-numbers list all read it); the register's own totals
  (tax, payment numbers, payouts) are ADDED to a line, never put
  over what a department was put on it.
- **Gross or net MCM, per day** (`mcm_reports_net`). MCM `SalesAmount`
  is gross when Passport's "Calculate Net Sales for MCM and ISM" is off
  (for example 2,150.40 − 2.40 promotions = MSM 2,148.00; 1,875.25 −
  5.25 refunds = 1,870.00) and already net when it is on. The day's MSM
  `totalizer / sales / sales` (each report's first, added over the
  day's reports) decides: Σ SalesAmount equal to it (±1¢) while Σ
  SalesAmount + the minus amounts is not → net, the gross is worked
  back (net − discounts − refunds). Anything else (no MSM, no
  discounts or refunds, neither matching) → gross, as before. Never
  subtract twice. `DiscountAmount` is taken off with `PromotionAmount`
  since 2026-12-16 (it was left in before; always 0 in the samples).
- **Discounts and refunds on lines of their own** (owner, 2026-12-16,
  P17). Each department has its sales line plus an optional
  `discount_line` (DiscountAmount + PromotionAmount) and `refund_line`
  (RefundAmount) on `retail_store_book_account` (migration
  `b6e3d9a1f4c7`; NULL = left in its sales). The four cases
  (`DepartmentAmounts.sales_line_cents`; gross 1,000, discounts −50,
  refunds −20): both apart → 1,000 / −50 / −20; discounts only → 980 /
  −50; refunds only → 950 / −20; neither → 930, exactly as before.
  **The department's lines always add up to its net sale**, so a
  negative department (a payout) keeps its sign. Pre-tax only: TLM tax
  is never mixed in.
  - The amounts taken apart go on their line as the register signs
    them (minus) on a Sales line, subtracted (a plus figure) on a
    Tenders line (`apart_effect`): In minus Out is the net sale either
    way.
  - A `merchandise` department stays in the tax report split (net):
    what it takes apart is added back to its Taxable / Non Tax side
    (by its `is_taxable`), so the day's total is unchanged. A
    department on a line by hand is still taken out of the tax report
    at its net.
  - A department on `none`, or a discount / refund line that is
    switched off or no longer on the sheet, keeps them in its sales:
    no money is ever dropped.
  - Only the department's discount or refund taken apart while it
    still follows its type is stored with `line = "type"`
    (`FOLLOW_TYPE`), so it keeps following its type; both back in the
    sales and the type's line = no row. A save that leaves the two
    fields out keeps them as stored.
  - A line with a department's discounts or refunds on it is in use
    (cannot be deleted or change column).
  - The MSM "Refunds" / "Discounts" lines stay shown, never in the
    total, and are never a place for these (`NOT_IN_TOTAL_FIELDS`).
- **A moved department must leave its old line.** `apply_import(...,
  complete=True)` empties a box the register filled and no longer
  reports (a typed number stays) and drops its original;
  `is_pending` is true for such a day, so the day page takes it again
  when it is opened. A locked day keeps its figures until unlocked.
- **Payment types are the store's** (owner, 2026-12-14; the page's
  Payment types tab, `Services/payment_types.py`, table
  `retail_store_payment_type`). Each register number goes to `cash`
  (the drawer, no line), `card` (added to Cards), `pump` (added to Gas
  POS Cards) or `none` (off the sheet, not listed as unplaced), with
  the store's own name for it.
  **The numbers alone fill a payment line** (owner, 2026-12-25: "number
  se hi pharo aur koi faltu field ha toh hata do"). Never read the
  register's `outsideFuelSales` total beside them: it is fuel only
  (`outsideWashSales` is a row of its own; the CRIND payment amounts
  hold both, MDE-5025A report FAQ), so a car wash at the pump left the
  day short, and a pump number on Cards counted twice. Nor its
  `methodOfPaymentTotals / houseAccount` rows (two, proprietary and
  store): the same money as the number. All the numbers together are
  the sales plus the tax, but for a prepay not pumped at the close
  (p. 20-10). A pump number put on Cards moves money between two lines
  and leaves over / short alone.
  **Every store starts with six numbers set up** (`READY_MADE`; owner,
  2026-12-28: "haar store k liya uper wala hi kardo but agar usko edit
  karna ho toh kar sake aur delete ki permission ho toh delete bhi kar
  sake"; until then nothing was filled in): 1 Cash, 3 Credit Card, 4
  Debit Card, 8 EBT Food, 202 Pump Credit, 203 Pump Debit. Every case:
  [`SCENARIOS.md`](SCENARIOS.md).
  - They are worked out on read and never written into a store. Read
    the numbers through `payment_places`, **never by a query on
    `StorePaymentType`**: it has only what a store changed.
  - Only with `register_day_book` on: without it there is no page to
    change one on, so the fuel book of such a store takes no number for
    a card either.
  - Making one another kind for the first time moves the days taken
    before it (`first_answers`), as for a number nobody had set: what
    they followed was the program's answer. A new name alone does not.
  - The store's row wins, for that store only. Deleting one keeps a row
    with `place = "removed"` (`REMOVED`, never leaves
    `payment_types.py`), or it would come back.
  - **Any other number is never guessed** (owner, 2026-12-15: "har
    store ka MOP alag hota, map karna parega; jo missing hoga woh apne
    ko bata de"): it goes on no line, the day lists it as unplaced, and
    the bell's `payment_types.unplaced` item counts every one the
    register used in the last 30 store days (`unplaced_summary`). So
    does a deleted one the register sends after all.

  Two more places (owner, 2026-12-16): `ebt` (P9, "haan EBT ki alag
  line hogi") and `loyalty` (P7: Cartzie's `loyaltyOffer` is a TENDER
  the store funds: items 10.00 + tax .83 = loyaltyOffer 1.00 + card
  9.83, so the $1 must sit in Out or the day looks short). Each adds
  its numbers to a built-in Out line of its own, EBT and Loyalty
  Rewards (`PLACE_LINES`), both `default_off`: the line is on while a
  number is there and a register line only then. **Never by what the
  register sent**: a line that came with the first EBT money went with
  it too, and a day sent again kept its old EBT beside the corrected
  card. A store that switched the line off keeps it off until it puts a
  new number there (`save_payment_types`, audited with it). A person
  cannot add a line of the store's own called like a built-in one shown
  on that side, or rename one so (`check_line_name`); where such a line was there
  first, the built-in one stays off until that one is deleted. The tab lists the six, every number the
  register reported (its latest business-day amount) and every one the
  store set; saving goes through `PUT /storebook/accounts` (`payment_types`),
  audited with the departments.
- **A store adds a payment type itself** (owner, 2026-12-24: "agar new
  store hua toh us mein toh dalna pharega"): "Add payment type" on that
  tab, number, name and "What kind of payment is it?" (owner,
  2026-12-24: plain kinds, never "Goes to" and the names of lines). A day
  close names only the ways of paying used that day, so a new store cannot
  wait for it; Passport prints them all in its Tender Code Report
  (Reference Manual
  MDE-5025A, p. 20-46; a tender's fields, p. 14-18 to 14-22). Its other
  boxes (group, receipt text, NACS code) feed no figure here and are
  not asked.
  - Every payment is for a sale that is in In, so one on no line makes
    the day look short. Two more places say where the rest go: `house`
    (House Account) and `own`: a
    line of its own in Out called by its name (`line` on the row: gift
    card, coupon, delivery app, drive off). `none` says so under it.
  - Adding is only for a new number (`add` on the change): one a second
    person has put in meanwhile is refused, never changed.
  - A number the register never sent touches no day: only the days that
    have a newly placed number are taken again (`days_with`).
  - It may not be called like a built-in payment line (House Account,
    EBT, Cards…): two lines of one name.
  - The own line is made by that Save, shared by a second number of the
    name, "Gift Card Payments" when In has a "Gift Card". It follows the
    payment type's name while it is only its, cannot be deleted while a
    number is on it, and goes when the number leaves it empty
    (`made_for_payment`; a line a person added by hand stays).
  - `DELETE /storebook/payment-types/{code}` (the same Delete box) is
    for a number this store does not have, typed by mistake or one of
    the six: one the register has sent is refused (409), it would only
    come back as not set up; its kind is changed instead. Passport itself
    never deletes a tender.
- A merchandise department put on any line but Taxable comes out of
  the tax report's TAXED total when its department setup says
  `is_taxable`, else out of the untaxed one (`_out_of_taxed`);
  anything put on Taxable comes out of the taxed total. A wrong
  setup shows as the `tax_split` problem, never as a quiet figure.

## Ready-made lines, basic to advanced
`Services/starter_lines.py`, table `retail_starter_line` (platform-wide,
no store), migration `a9d3f6b1e8c4` with 17 to start from. The owner
(2026-12-22): the superadmin prepares the Retail setup for all stores,
each store changes or adds the rest itself.

- The superadmin edits ONE list: System → Starting fields
  (`frontend/src/routes/SuperadminStarterLines.tsx`, staff area
  `sa_starter_lines`, audited). Levels: `basic`, `more`, `advanced`.
- They are offered in the Add field popup (Chart of accounts, Custom
  fields) once In or Out is chosen: a press on one fills in its name. What it
  saves is its own line. **Changing the list changes no store.**

## The Expenses tab
The Daily book page has two tabs, Daily and Expenses
(`StoreBookTabs.tsx`; owner, 2026-12-30). Expenses holds what the store
paid by check, bank, card or other cash, and its other income: it goes to
the Retail P&L and **never moves a day** (RetailPL CLAUDE.md). Cash that
left the register is the day's own: a Custom field or Cash Purchases.

## Opening Balance and yesterday's closing cash
The day answers `previous_closing` (`formulas.previous_entry`: the
closing cash counted on the store's sheet before this one; one that only
a vendor's cash invoice made is no such sheet, `made_by_invoices`). The page
shows it under Opening Balance with a Use button; it is **never filled
by itself**, because both figures are what a person counted.

## The store's own lines: Custom fields
`Services/lines.py`, tables `retail_store_book_line` and
`retail_store_daily_line_value`. On screen a line is a **field**: Chart
of accounts → Custom fields, a card for In and one for Out, "Add field"
over them and "Edit fields" on each (`StoreBookLines.tsx`; owner,
2026-12-29: "add aur edit line jo araha ha daily book mein woo waha se
hata du"). The Daily book only takes the amounts. The owner (2026-11-28):
every store has its own daily book fields; two of their stores show
different sets.

- **The platform makes them, not the store** (owner, 2026-12-29: "store
  walay ko add line ki permission nahi do ... jab starting mein new store
  setup karuga toh mein khud permission on kar k sub set kar duga").
  `custom_fields.update` (see, add, rename, the built-in ones' switch) and
  `custom_fields.delete` are off for every store, its Admin included,
  until turned on for one store (store page → Roles → Admin). Taken
  away again, no role or person there keeps it (Auth INVARIANTS), and the
  fields and their money stay and are typed into as before. With a
  register or without one. "Switch on" beside money named on a day asks
  the update box. In / Out for a department and a payment
  type's own line are the register's money and stay with
  `chart_of_accounts.update`. Every case: [`SCENARIOS.md`](SCENARIOS.md).
- **Adding a field**: In (Sales) or Out (Tenders), a name (unique among
  the store's own, at most 40, never a built-in one's shown on that side:
  `check_line_name`) and one tick, "Count it as sales / an
  expense on the Retail P&L". Ticked = `revenue` / `expense`, not ticked
  = `liability` / `tender` (a ready-made one keeps its own category). A
  changed tick counts for the months before too, and the form says so.
  A deleted field's name brings that one back instead of a second one,
  its tick as it was (`bring_back`). A built-in line and an own one of the same name are
  never on together on one side, or the same money counts twice:
  `check_line_name` asks on a new name, on switching on and on moving a
  line across; a payment type does not switch the built-in one on beside
  it (`save_payment_types`), and a line the app makes for a payment type
  or a department takes another name.
  Its key is `line:<id>`;
  it sits at the end of its column in the section `store_lines`
  ("Your Lines"; the day page shows no such heading: they read on from
  the lines above, owner 2026-12-24). Its Sales and Tenders lines are chart of accounts
  targets (`store_targets`), its Deposit lines are not, like the
  built-in ones.
- **A built-in line the store does not use is switched off**, by who
  holds the Custom fields box; the store's own has no switch, only Delete
  (below). No row = the line's default (on, or off for a `default_off`
  one; a payment line is on while a number is on it); Opening Balance and Closing Cash cannot be switched off (422).
  The register never fills a built-in line that is off. **A day that
  holds money on a line still shows it**: off clears an empty box (0.00
  is one), never money, unless the register sends that day again with
  another figure (`register_day._kept`). The register's extra lines
  (pay-ins, safe loan...) are the exception: off means "not in our
  count", so the next take empties what the register put there.
- **Rename and Delete** only its own lines (owner, 2026-12-30: "archive
  ka button q ha? remove aur add hona chiya"; until then one with money
  on a day could only be switched off). `delete_line`: one with nothing
  on any day goes whole; one with money stays behind as deleted
  (`hidden`), so its days, the totals and the Retail P&L keep it and its
  name, while a new day, the lists and the pickers do not show it. The
  same name added again on that side brings it back. One a department or
  a payment type is on, or a formula names, is not deleted, and says who
  is on it: the register would go on filling it. The same where
  `register_day_book` is not on: the tabs of the Chart of accounts that
  would move them are not there, so it says that DineroBook support
  switches the day close on. So
  **nothing is ever on a deleted field, and no figure moves with a
  delete** (one that took them off by itself was tried on 2026-12-30:
  what is taken off a field goes somewhere, and the days it was on it are
  counted again). One with something on it was switched off before
  2026-12-30 and is a field like any other, on its card, to be freed there
  (`deleted_lines`). A department that comes back does not bring one back
  (`leave_deleted_lines`), nor does its new name rename one (`follow_name`),
  nor a page open since before while a built-in line has its name
  (`_back_in_use`).
- **A deleted field stands in for the built-in line of its name**
  (`Services/stand_ins.py`): on a day that has money on it ("EBT", typed
  before the register filled the book) and nothing on the built-in one, it
  **is** that line. What the register or a vendor's cash invoice says for
  the line stands under its box, with Use, never in it, and the built-in
  line is not on that day. Emptied, the day has the built-in line again.
  It holds because nothing is on a deleted field: what the register says is
  the built-in line's. Worked out on read, nothing is stored about it. What
  fills a built-in line's box asks `stand_ins`; never a rule of its own
  beside it.
- Every money path takes both kinds of key: `update_entry`,
  `apply_import`, `restore_original`, `column_totals` (so the month
  page and over/short count them). The Retail P&L reads them by their
  category; the Monthly P&L (MSB) does not.

## Every line is an account; formulas
`Services/formulas.py`, migration `a3d8f1c6e9b2` (phase 3 of the
owner's retail engine, 2026-12-10). **No page makes a code, a formula, a
carried line or a hidden one any more** (the Lines tab's long form went
on 2026-12-24; "Add field" makes plain typed lines). The engine stays:
lines made before keep working, and phase 4 builds on it. The routes
still take these fields.

- **A code** names each line in a formula: a built-in line's key in
  capitals (`BUILTIN_CODES`, fixed), a store's own line its own
  (`StoreBookLine.code`, unique in the store, made from the name when
  left empty, never a built-in code or a formula word, `RESERVED`).
- **A category** (revenue, liability, asset, expense, cogs, tender,
  equity) for the Retail P&L; a built-in line's is fixed
  (`BUILTIN_CATEGORY`). `cogs` (Cost of goods, owner 2026-12-11) is
  what the goods sold cost, so the P&L can show gross profit; the
  register's Cash Purchases line is one, as Modisoft keeps it.
- **In the total**: a store's own line may be a subtotal (`in_total`
  false): shown, never added into its column.
- **A fourth column, `hidden`** (Hidden, P&L only): on no column of
  the cash count; the day page shows it last, "Not in the cash count".
- **Where its figure comes from** (`source`): `entry` (typed, or its
  departments), `formula`, or `carry` (another line's figure on the
  store's previous day: an opening check is yesterday's closing check;
  only a typed / register line can be carried).
- **A formula** is `+ - * / ( )` over codes, `SUM_SECTION(IN|OUT|
  DEPOSIT)` (the column's in-total lines, never itself),
  `SALES_TAX_RATE` (Store info) and `COMMISSION(<type>)` (the percent
  that counted that day on the store's own departments that were of the
  type then, the lowest when they differ; one that joins, leaves or is
  deleted later moves no day before; never the type's own). Rates come from settings, never typed (owner); a plain number
  is allowed for what no setting holds (`* 100`). Figures read as
  dollars, the result is rounded half up to the cent; a division by
  zero is 0.
- **Worked figures are never stored**: `worked_day` works them out on
  every read, and `column_totals(entry, worked.totals)` /
  `over_short_cents` / `month_summary` count them. Nothing a person
  typed is touched. A worked line cannot be typed (422), the register
  never fills one (`store_targets` leaves it out).
- **Checked when saved** (`check_chart`, 422 in words): an unknown
  code or type, a line using itself, two formulas using each other, a
  line in a column's total that adds that column up. A line another
  line's formula names keeps its code and cannot be deleted
  (`used_by`). A line holding figures or departments (or made for a
  type) stays in its column and cannot become a worked one.
- The owner's three examples are `tests/Modules/StoreBook/
  test_formulas.py`. Example 3's stated totals do not add up; the test
  holds what its listed lines add up to (owner: check on a real store).
- The Retail P&L reads the categories and the hidden lines
  (`api/Modules/RetailPL/CLAUDE.md`).
- Not yet: the Daily book drawn from the chart (phase 4), a
  department's Primary / Tax COA.
