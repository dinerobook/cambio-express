# Fuel — the gas station's fuel book (Retail)

> Loaded automatically when Claude reads a file in this folder. The
> SPA side is `frontend/src/routes/FuelDay.tsx`,
> `frontend/src/routes/FuelGrades.tsx` and `frontend/src/api/fuel.ts`.

**On by itself in every Retail store, with a switch to turn it off**
(owner, 2026-12-28: "sub store k lya on rakho ... agar kabhi off karna
huwa kisi ko toh off kar sake q k sub retail k pass gas nahi honta";
until then off until switched on). Flag `fuel_book`: the store's own
switch wins, else the Day close module answers (`FOLLOWS_MODULE` in
`api/Modules/Billing/Services/feature_flags.py`), never the stored
default: live still holds the old "off". Every route is a 404 while it
is off. A store that never saved anything on Fuel must read the same
Retail P&L, notes too, with it on as with it off (`fuel_costs` answers
nothing then: it reads `own_grades`, never the ready-made ones). Every case: [`SCENARIOS.md`](SCENARIOS.md). Its rights
are its own three areas (owner, 2026-12-28; until then the daily
book's): `fuel` View / Edit is the day, `fuel_invoices` the invoices,
the payments and so **every cost** (the day answers no cost per gallon
without its View), `fuel_setup` Edit / Delete the grades. Never ask
`day_close` in this module. The owner asked for it on 2026-11-28, modelled on
the fuel pages of the back office the stores use today; the formula
below reproduced 17 real days of it (11/11 – 11/27/2026).

## The day
The register's gallons and sales for a day are the fuel reports filed
under that `book_date` (the date holding most of the close, not
Passport's BusinessDate; StoreBook CLAUDE.md "Which day a register close
belongs to").

One row per grade (`retail_fuel_day_line`, only what a person typed):

    opening     = the last closing stick, carried forward
    books       = opening + delivered − sold − what the blends took
    over/short  = closing stick − books

- **Sold** is the register's fuel report (FGM, the business-day
  report only: every pump position and price tier added up,
  `register_sales`) unless a person typed a number. A typed number is
  kept over the register's; typing the register's own figure back
  stores "take the register's" (NULL), so a later report still
  reaches it.
- **Delivered** is the day's fuel invoices (below) unless a person
  typed a number; typing the invoices' own figure back stores NULL, so
  a corrected invoice still reaches the day. The **closing stick**
  (inches and gallons, both typed: no tank chart) is typed. The register sends no tank
  readings (its TPM files arrive empty at the stores we have).
- **A blend has no tank** (Plus = 66% Regular + 34% Super at the
  store we read). Its gallons sold come out of the tanks it is mixed
  from by their share (`blend_out_gallons`); it has no opening, books
  or stick of its own.
- **A day nobody stuck never opens the next day at 0** (the old back
  office does, and its over / short is then meaningless): the opening
  is the last reading carried forward through the days between, each
  day's deliveries added and sales taken off, marked
  `opening_estimated` with `opening_from`. No reading in the last
  `LOOKBACK_DAYS`: no opening, no books, no over / short.
- **No gallons sold known, no over / short** (`sold_missing`): a stick
  read over a day with no fuel report and nothing typed names that day
  instead of calling every gallon a loss. 0 is typed for a day the store
  was shut.
- **The same delivery on two days** (typed on one, its invoice dated
  another, within `SAME_DELIVERY_DAYS`) is pointed out
  (`delivery_again`), never taken off by itself.
- A save sends only the numbers a person changed.
- An over / short of `LARGE_OVER_SHORT_GALLONS` or more is flagged: a
  misread stick shows as a big over one day and a big short the next.
- **Opening a day writes nothing.** The first save creates the
  `retail_fuel_day` row.
- A grade number the register sold that is not set up is listed
  (`unset`), never guessed onto a grade.

## Grades
**Every store starts with three** (owner, 2026-12-29: "jese payment
types already sub store mein bani hui hongi wese hi fuel grade bhi banw
huway hongay aur permission hongi toh delete hongay warna toh srif
edit"): 001 Regular, 002 Plus (66% Regular + 34% Super), 003 Super.
`Services/ready_grades.py`; read its docstring before changing a grade.
- **Read a store's grades through `store_grades`, never by a query on
  `FuelGrade`**: a store that saved nothing has no rows, and one that
  deleted them all has a `removed` row that is no grade.
- They are shown, not written: their ids are below zero until the first
  thing the store saves on Fuel writes all three as its own
  (`make_own`). Whatever saves something on a grade takes it from
  `own_grade` (an invoice: `make_own`, then `stored_id`). An id below
  zero from a page opened before still finds its grade while that has
  its number **and** its name; after that it is refused
  (`GRADES_CHANGED`), or Super's stick would land on the Diesel that
  took its number.
- So a page may see a grade's id change once, while somebody types: the
  day keeps a grade's boxes under the key it was first seen with
  (`nextRowKeys`), a popup works on the list it opened with. A typed box
  whose grade is not on the page any more counts as not saved, and a
  refused save makes the pages read afresh when next opened
  (`readAgainWhenOpened`), never behind what is typed.
- The last grade deleted leaves a `removed` row of its own, never the
  grade's row marked: the foreign key must stop a delete beside a save.
- A store with a grade of its own has exactly its own: the ready-made
  ones never join them, or a blend it did not set up would change its
  past days.
- **Any other number is never guessed**, Diesel's too: one set of
  register files sells it as 021, one has none.

`retail_fuel_grade`: the register's grade number (`code`, text,
"001"), a name, `tank` or `blend`. `retail_fuel_blend_part`: a blend's
shares of grades with a tank, adding up to 100%. A grade in a blend
keeps its tank; a grade holding typed figures, sold by the register
(`has_figures`; a report's row of 0 gallons and $0.00 is no sale) or in a blend (`in_use`) is never deleted (409), and the
page says which; any other needs `fuel_setup.delete`.

## Invoices (owner, 2026-12-15)
`retail_fuel_invoice` + `retail_fuel_invoice_line`
(`Services/invoices.py`, Fuel → Invoices tab): date, payee, invoice and
BOL numbers, and per TANK grade the net gallons and the line's amount.
No fee / freight / tax breakdown: the owner types the total ("fees alag
dikhane ki zarurat q ha? total amount likh den gay"); the invoice total
is its lines, cost per gallon = amount / gallons (shown under Delivered
on the day; the Retail P&L's fuel profit and over / short at cost read it).
Rights: `fuel_invoices` View to list, Add for a new one, Edit to
change, Delete for an invoice or an own card fee (off until the
platform turns it on; undoing a payment stays with Edit), all audited. The same number from the same payee is refused (409).

## Payments (owner, 2026-12-15)
`Services/payments.py`, Fuel → Payments tab. The jobber holds the card
money of **every** card the store takes, inside and at the pump (owner:
"saare cards"): the register payment numbers that are `card` or `pump`
on Chart of accounts → Payment types (3, 4, 202 and 203 until the store
says otherwise; read through `payment_places`), named as they are named
there. One card row per book day and payment number:

    net  = gross − fee              (fee optional, empty = 0)
    due  = unpaid invoices − unpaid card rows' net + fees of their own

`retail_fuel_card_fee` holds a typed fee (a card row's, or one of its
own with `code` NULL, e.g. a monthly fee). A payment
(`retail_fuel_payment` + `_item`) settles invoices (+), card rows (−)
and fees (+); what it settled is not open again until the payment is
undone. A payment carries the amount the person saw and is refused (409)
when the items no longer come to it. A paid invoice cannot be changed or deleted (409); a paid card
row's fee cannot change. Every write is audited.

## Not built yet (`BACKLOG.md`)
The fuel page's link to the daily book's fuel line; a fuel payment's
card total typed by hand (its rows come only from the register).

## What the gallons sold cost
`Services/cost.py`, read by the Retail P&L
(`api/Modules/RetailPL/CLAUDE.md`): the weighted average per tank,
rolled from the store's first figure so a past day never changes; a
delivery is averaged in before its own day's sales; a blend costs its
parts at their share; a cost nobody knows is None, never 0.
