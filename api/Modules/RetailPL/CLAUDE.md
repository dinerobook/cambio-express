# RetailPL — the Retail P&L, and the expenses typed for it

> Loaded automatically when Claude reads a file in this folder. The
> SPA side is `frontend/src/routes/RetailPL.tsx`,
> `frontend/src/components/RetailPLFigureForm.tsx`,
> `frontend/src/api/retailPl.ts`, `frontend/src/lib/retailPl.ts`, and for
> the expenses `frontend/src/routes/StoreBookExpenses.tsx`,
> `frontend/src/components/ExpenseForm.tsx`,
> `frontend/src/components/ExpenseCategories.tsx`,
> `frontend/src/api/expenses.ts`. Every case and its test:
> [`SCENARIOS.md`](SCENARIOS.md).

Retail → Retail P&L (`/retail-pl`, module `module_day_close`, rights
`retail_pl.read` / `retail_pl.update`). Phase 5 of the owner's retail
engine (2026-12-22). Every total is worked out on each read
(`Services/__init__.py`); nothing but a person's own words is stored.

## Nothing is typed on the P&L (owner, 2026-12-30)
"Daily entry karte ha, woo P&L mein toh koi entry nahi karte."
- **An expense and other income are typed on Retail → Daily book →
  Expenses** (`/store-book/expenses`, `Services/entries.py`, table
  `retail_pl_entry`, box `expenses`): what for, amount, date, how it was
  paid (check, bank, card, other cash), note. They reach the statement
  by themselves and **never move a day's over / short**: cash that left
  the register is the day's own (a Custom field, Cash purchases). A
  locked day still takes one.
- The statement keeps only "Change", a month's figure in place of the
  automatic one (rule 3), and "Leave out" on a bank name.
- **The names are Retail's own list** (Setup → Chart of accounts →
  Expense categories, `Services/expense_categories.py`, table
  `retail_expense_category`, slug `rec_<id>`, box `expense_categories`),
  picked for an expense, for a bank row and by a bank rule. Add, Edit,
  Delete, **never an archive** (owner: "remove aur add hona chiya na"):
  a deleted name leaves the pickers and keeps its past amounts, and the
  same name added again is that one, back. Never two of one name, across
  both halves. A name a bank rule uses is not deleted. Nothing is put
  into a store by itself: the superadmin's names for its kind of shop
  are ticked by a person. Goods, fuel, the lottery's commission and bank
  charges are built in; bank charges only without money services, whose
  Monthly P&L has the shared account's (`built_in_kinds`).
- **Both Deletes are boxes of their own, off until the platform turns
  them on** (an expense's was on from the start only where the old Delete
  of the Retail P&L was).
- **Lines of one name read as one** on the page ("Rent" of a Custom
  field, of the Expenses tab and of the bank: `byName`,
  `lib/retailPl.ts`), opening to its parts. Only the page joins them:
  the answer keeps each part with its own source, and no total moves.

## Three rules the owner gave (2026-12-22)
1. **Reconciling is optional.** Not every store connects a bank, counts
   its cash or sticks its tanks. The statement is whole without any of
   them: everything can be typed on the Daily book and its Expenses tab.
   What nobody counted is one calm sentence, never a loss, never a list
   of jobs.
2. **Typing works beside an automatic bank.** What a person typed
   always counts. The bank row that is the same money (same category
   and amount, at most `SAME_MONEY_DAYS` apart; as many pairs as can
   be, then the nearest) is the one left out (`same_money`). An expense
   paid in other cash never reaches the bank, so it pairs with no row.
3. **An automatic figure fills its box and the box stays open.** Any
   line that filled itself, and the fuel's cost, can be changed for a
   month (`Services/figures.py`, table `retail_pl_figure`). The changed
   figure counts whatever arrives later; the automatic one shows under
   it, with a button back. Never lock a line because something fills it.
   **It never counts money twice:** what another line counts since then
   (`MOVED`, `moved_cents`: the person typed that bill) comes off it,
   and with no money left on its line it is named under "Not counted"
   (`changed`). On the three lines vendor invoices are on, an invoice
   may move at any time: there a changed figure is what was said, and
   **never more than what the line comes to by itself now and what the
   person had put on top of it** (`_counting`, `auto_then_cents`). That
   one sentence is the whole rule. Never follow single invoices, days or
   time stamps for it: that was built four ways (2026-12-29), and each
   time a reader found money counted twice.

## Where each figure comes from
| Part | From |
|---|---|
| Sales, cost, expenses | the Daily book's lines by their category (`BUILTIN_CATEGORY`, a store's own by the chart of accounts); sales tax and other liabilities are not sales |
| Cost of goods | also Retail → Purchases by invoice date, paid or not, once **verified**; until then it is named under "Not counted" (`to_verify`). One paid from the register's cash is already the Daily book's Cash purchases, verified or not (`paid_from_register`) |
| For store use (Expenses) | the invoice lines a person marked so (`Services/invoices.py`): off the cost of goods, never on top of it, so the two are always the invoice's whole money. Of a register-cash invoice it comes off that day's Cash purchases, goods first: the Daily book keeps the whole |
| Fuel | the Daily book's fuel sales; the cost is the tanks' weighted average (`api/Modules/Fuel/Services/cost.py`) |
| Lottery | the commission only: a Daily book commission line, else typed, else the estimate |
| Other commissions | the estimate, on their own line |
| Expenses, other income | the Expenses tab by its date, and the bank rows on one of Retail's names by booking day |
| Over / short | only days whose closing cash is typed. **A lock is not a count** |

- **Every vendor invoice is on the statement once, and
  `Services/invoices.py` alone says on which line and day.** Cash
  purchases is what a day
  comes to (`cash_days`, StoreBook), not what its box holds: a locked
  sheet cannot take an invoice that came later. The day's over / short
  moves with it, and the page names the day (`cash_days_differ`).
- **A worked-out line made of lines already counted is left out**
  (`book_plan`: a total, a percent of sales in the same half).
- **Fuel: bills or invoices, month by month.** A month with a priced
  fuel invoice, and the two after it (`INVOICE_MONTHS_AFTER`), use the
  tanks' average cost, and money paid for fuel is left out: it pays for
  a delivery the tanks already hold. Any other month sets its bills
  against its sales. An invoice with no amount says nothing of the cost.
- **A cost nobody knows is never profit.** Fuel sold with no cost known,
  money with no gallons, and what the Daily book has beyond the Fuel
  book's grades are taken off the profit and named. A tank off by 1,000
  gallons or more is a typing mistake: named, not counted.
- **A bank refund takes back what it refunds** (signed amounts, by the
  category's half); it is never the copy of a typed amount.
- **A Daily book commission line holds a typed commission back only in a
  month it comes to something** (`line_months`).
- **The estimate** (`Services/commission.py`, owner 2026-12-23):
  each day's money on the department's Daily book line x the percent
  that counted that day (`commission_periods`, DayClose; a new percent
  never moves the days before its start); a line that is store sales earns none
  on top. Departments with different percents (or prizes) on one line,
  and refunds taken apart, are split by the register's day report: each
  one's own net sale; the lowest percent where nothing splits it.
  - It is the last resort: a typed / bank lottery commission that counts, or
    a Daily book line of the store's own that already holds the
    commission (`own_lines`: a formula on the sales, or a line a person
    calls "... commission") and comes to something, replaces the whole
    month (`real_commission`). Never added to them.
  - The box stays open like every automatic one: a figure a person said
    stays, whatever the percent does later.
  - The estimate itself is worked out on every read, each day with the
    percent of that day.
  - **Moving, renumbering, re-placing the refunds of, deleting a
    department or giving it another answer leaves the days before it**
    as they were
    (`DepartmentPastLine`, StoreBook `remember_line`: where it was, its
    numbers, percent and negative tick, from which day to which; the time on no line
    too, `none`, so one put on a shared line today says nothing of its
    older days). Adding one never changes a day before it came. A day
    before everybody takes the first ones' percent of that day
    (`SoldLine.early`).
  - What was given back comes off the departments whose refunds or
    discounts go to that line, by the crew of that day; a line switched
    off does not count.
  - A changed lottery figure is dated on the month's last day, so the
    whole month's estimate comes off there with it.
- **A day with only its closing cash typed is no profit** (`CASH_COUNTS`).
- **A new name is made where it is typed** (`new_name`): a store starts
  with no Rent. One save makes the name and the expense, or neither.
- **The name picked decides the statement** (owner, 2026-12-30): a bank
  row on a `rec_` name is here, one on a money services name on the
  Monthly P&L, never on both. Bank charges are the shared account's: on
  the Monthly P&L, and here only in a store without money services.
  Money left on a money services name after they were switched off is on
  neither, so it is named under "Not counted" (`left_behind`), and so is
  an amount typed on a name that is not the store's (`no_name`).
- **The year-end tax pack** (Admin `tax_pack.py`) has the statement as a
  file, month by month (`Services/year_file.py`), for who holds this
  page's box.
- **The dates asked for never change a day's figure.** What needs a
  month (bills or invoices, whose commission) looks at the whole month;
  pairs are found over everything typed. Two halves add up to the
  month. A changed figure is applied on its month's last day.
- Money not counted is listed with its reason (`LeftOut`), never
  dropped quietly. A bank category can be left out and counted again
  (`retail_pl_bank_line`).

Checked 2026-12-22 against vendor documentation (S2K, Petrosoft, SSCS:
weighted average fuel cost, a delivery averaged in before the day's
sales) and a copy of the two real sample stores.

Tests: `tests/Modules/RetailPL/`.
