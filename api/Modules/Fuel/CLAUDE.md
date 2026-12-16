# Fuel — the gas station's fuel book (Retail)

> Loaded automatically when Claude reads a file in this folder. The
> SPA side is `frontend/src/routes/FuelDay.tsx`,
> `frontend/src/routes/FuelGrades.tsx` and `frontend/src/api/fuel.ts`.

Opt-in per store: flag `fuel_book` (off by default, in
`OPT_IN_NAV_FLAG_KEYS`), every route a 404 while it is off. Rights are
the daily book's: `day_close.read` to see, `day_close.update` to type
or set up grades. The owner asked for it on 2026-11-28, modelled on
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
- **Delivered** and the **closing stick** (inches and gallons, both
  typed: no tank chart) are typed. The register sends no tank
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
- An over / short of `LARGE_OVER_SHORT_GALLONS` or more is flagged: a
  misread stick shows as a big over one day and a big short the next.
- **Opening a day writes nothing.** The first save creates the
  `retail_fuel_day` row.
- A grade number the register sold that is not set up is listed
  (`unset`), never guessed onto a grade.

## Grades
`retail_fuel_grade`: the register's grade number (`code`, text,
"001"), a name, `tank` or `blend`. `retail_fuel_blend_part`: a blend's
shares of grades with a tank, adding up to 100%. A grade in a blend
keeps its tank; a grade holding typed figures or in a blend is never
deleted (409).

## Not built yet (`BACKLOG.md`)
Fuel invoices (gallons delivered and the cost per gallon from the
jobber's invoice), fuel payments and what is owed (unpaid invoices
less the card sales the jobber keeps), the fuel page's link to the
daily book's fuel line.
