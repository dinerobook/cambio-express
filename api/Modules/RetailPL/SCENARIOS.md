# Expenses: every case, and its test

The owner, 2026-12-30: an expense is typed on the Daily book, never on
the P&L ("modisoft ya baki back office walay toh sirf daily entry karte
ha, woo P&L mein toh koi entry nahi karte"); the list of names has Add,
Edit and Delete, no Archive ("archive ka button q ha? remove aur add
hona chiya na"); money services and Retail are two modules that share
only what is the same thing, like the bank account ("dono alag module
ha toh share nahi honi chiya bs woo shareable ho jo same ho").

`tests/Modules/RetailPL/test_scenarios_table.py` fails when a test
named here is gone.

Words: "the tab" is Retail → Daily book → Expenses. "A name" is one of
Retail's own expense categories (Setup → Chart of accounts → Expense
categories, `retail_expense_category`, slug `rec_<id>`). The four
built-in kinds are Goods Bought For The Store, Fuel Bought, Lottery
Commission and Bank Charges.

## Adding, changing and deleting an expense

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | The rent, 1,200.00, Check, on the 5th | it is in that month's list and on the Retail P&L under Expenses; the day's over / short does not move | `test_an_expense_is_on_the_tab_and_on_the_pl` |
| 2 | An ATM commission under "+ Add other income" | the second list, and Other income on the P&L | `test_other_income_is_a_list_of_its_own` |
| 3 | No name picked, no way of paying picked, no amount, 0, a minus, "abc", a huge number | refused beside its box, nothing saved | `test_what_an_expense_needs`, `StoreBookExpenses: says beside each box what is missing` |
| 4 | An expense's name sent for other income, or the other way round | refused: the two lists never mix | `test_a_name_belongs_to_one_list` |
| 5 | Changed: amount, date, name, how paid, note | the P&L follows, in both months when the date moves | `test_a_change_moves_the_money` |
| 6 | An amount typed before 2026-12-30, with no "how paid" | listed with a dash; saved again unchanged it stays as it is | `test_an_old_amount_saves_without_how_it_was_paid` |
| 7 | An amount whose name was deleted since | it keeps the name, and can be changed without picking another | `test_a_deleted_name_stays_on_its_amounts` |
| 8 | Deleted by someone who holds the box | gone from the list and the P&L; the popup says so first | `test_a_deleted_expense_is_off_the_pl`, `StoreBookExpenses: asks before it deletes, and says what happens to the P&L` |
| 9 | Two people open the same one, the second saves over the first | the second is told it changed since, nothing is lost silently | `test_the_second_save_is_told` |
| 9a | One saves while the other's change, or the delete of the name it is put on, is going through | it waits, then is told; the first one's stands | `test_a_save_that_waited_sees_what_the_other_did` |
| 10 | Changed after somebody else deleted it | "not found", nothing comes back | `test_a_deleted_one_cannot_be_changed` |
| 10a | Two people delete the same one | the second is told it is gone; no error page | `test_two_people_deleting_one` |
| 11 | A double click on "Add expense" | one amount: the button waits | `StoreBookExpenses: sends one expense for a double click` |
| 12 | The same amount typed twice on purpose (two bills of 50.00) | both count: a person's entry is theirs | `test_two_of_the_same_are_two` |
| 13 | A date in the coming year, or before the store began | taken: a post-dated check is real | `test_a_date_ahead_or_long_ago_is_taken` |
| 13a | A year typed wrong (2126, 0026), or a date in another shape | refused beside the date, on the page and by the server: no page would ever show that money | `test_a_wrong_year_is_refused`, `StoreBookExpenses: stops a wrong year beside the date` |
| 13b | One saved in the year 1 or 9999 before that question was asked | every page still opens and counts the others | `test_a_day_no_calendar_goes_before_breaks_no_page` |
| 14 | A day whose Daily book is locked | taken: it is not on the day's sheet, whose figures do not move | `test_a_locked_day_takes_an_expense` |
| 15 | Another store's expense, by its number | not found, for reading, changing and deleting | `test_another_stores_expense_is_not_there` |
| 16 | A store with no timezone, late in the evening | the popup opens on the day it is at the store, not the server's | `StoreBookExpenses: opens the popup on the day it is at the store` |
| 17 | "Goods Bought For The Store" | cost of goods on the P&L; the popup says a vendor's invoice goes on Purchases, in a store that has that page | `test_goods_bought_are_cost_of_goods`, `StoreBookExpenses: says where a vendor's invoice and a fuel invoice go`, `StoreBookExpenses: names no page the store does not have` |
| 18 | "Fuel Bought" in a month the fuel invoices already cost, or whose fuel cost a person changed | refused, and says where to go | `test_fuel_the_invoices_hold_is_refused` |
| 19 | "Lottery Commission" in a month a Daily book line works it out | refused, and says where to go | `test_a_commission_a_line_holds_is_refused` |
| 20 | "Bank Charges" typed by a shop without a bank feed | one Expenses line on the P&L | `test_bank_charges_can_be_typed` |
| 20a | "Bank Charges" at a store with money services too | not in the list, and refused by its kind, by its name and as a category: they are the shared account's, on the Monthly P&L. One typed before stays on the tab and is named under "Not counted" | `test_bank_charges_are_not_typed_at_a_store_with_both` |

## The list on the tab

| # | What happens | What is right | Test |
|---|---|---|---|
| 21 | A month with nothing | "No expenses in December yet", what to do and the button; no search and no filters | `StoreBookExpenses: says what to do in a month with nothing` |
| 22 | Search, the name, how it was paid | only those rows; the totals above stay the month's | `StoreBookExpenses: finds by note, by name and by how it was paid` |
| 22a | One added or changed while a filter would hide it, or in another month | the list goes to it: the month, and no filter; a filter it matches stays | `StoreBookExpenses: shows what was just saved, whatever the filter`, `StoreBookExpenses: keeps a filter the saved one matches` |
| 22b | A link to a name deleted since, with nothing on it this month | the whole list, and the box says "All" | `StoreBookExpenses: a name nobody knows filters nothing` |
| 22c | "+ Add expense" before the list came | it waits: no button that does nothing | `StoreBookExpenses: waits for the list before it offers Add` |
| 23 | The month before, and back; a link to a month | the stepper and the address say the month | `StoreBookExpenses: steps through the months in the address` |
| 24 | Someone who may read but not add | no Add button; a row opens to read | `StoreBookExpenses: lets someone who may only read open a row` |
| 25 | The Daily tab from here, and back | two tabs of one page, each with its own address, each shown to who may open it | `StoreBookTabs: shows each tab to whoever may open it` |
| 26 | A person with the Expenses box and not the Daily book's | "Daily book" in the menu opens the Expenses tab | `navConfig: the Daily book link opens the Expenses tab for who holds only that` |
| 27 | 400 amounts in a month | one read, and quick | `test_a_big_month_is_one_read` |

## The names

| # | What happens | What is right | Test |
|---|---|---|---|
| 28 | A brand-new store | no names; the page says what they are for, with both buttons; the built-in kinds stand there without buttons | `test_a_new_store_has_no_names`, `ExpenseCategories: says what to do when there are none` |
| 29 | Add "Rent" | in the popup's list and in Reconcile's, under Expenses | `test_a_new_name_is_in_every_picker` |
| 30 | "rent", " RENT ", or "Rent" under Other income while there is one | refused: never two of one name, across both lists | `test_never_two_of_one_name` |
| 31 | "Fuel Bought", "Lottery Commission", "Comisión de lotería", "Bank Charges", typed as a new name | refused: it is there already, built in | `test_a_built_in_kind_is_not_made_twice` |
| 32 | An empty name, spaces only, 61 letters | refused | `test_a_name_must_be_a_name` |
| 33 | Edit "Rent" to "Store rent" | past amounts, bank rows and changed figures show the new name; no total moves | `test_a_renamed_one_keeps_its_money` |
| 34 | Only its capitals changed | taken: it is the same one | `test_its_own_name_in_other_capitals` |
| 35 | Delete one that was used | it leaves every picker; its amounts keep it and stay on the P&L | `test_a_deleted_name_leaves_the_pickers` |
| 36 | Delete one a bank rule still puts rows on | refused: change the rule first, or its next row would land on a name that is gone | `test_a_name_a_rule_uses_stays` |
| 36a | Another store's name, by its number | not found, for changing and deleting | `test_another_stores_name_is_not_there` |
| 37 | The same name added again after its delete | the old one is back, with its past amounts: never two | `test_the_same_name_again_is_the_old_one` |
| 38 | Renamed to a name deleted earlier | taken; the deleted one stays deleted with its own past amounts | `test_a_rename_to_a_deleted_name` |
| 39 | Two people add the same name at the same moment | one row | `test_two_people_add_one_name` |
| 40 | A name typed in the Add expense popup | made and used in one save; the amount refused = no name made | `test_a_name_made_where_it_is_typed`, `test_a_refused_amount_makes_no_name` |
| 41 | The same, by someone without the box for names | no "add" in the list, and it says who adds one; the server refuses | `test_naming_one_needs_its_box`, `StoreBookExpenses: says who can add a name` |
| 42 | "Add starting categories" | ticks of the superadmin's list for the store's kind of shop, nothing ticked; those it has are ticked and closed; the button says how many | `test_the_starting_names_are_the_shops_own`, `ExpenseCategories: adds only the ticked ones` |
| 43 | The money services list | never offered here | `test_the_starting_names_are_the_shops_own` |
| 44 | The superadmin has no list for that kind | the button is not there | `ExpenseCategories: shows no starting button when there is no list` |
| 45 | The starting names sent twice | the second adds nothing | `test_the_starting_names_twice` |

## The Retail P&L

| # | What happens | What is right | Test |
|---|---|---|---|
| 46 | The page | no "Add an amount", no list of typed ones; a line typed on the tab says "Expenses tab" and leads there | `RetailPL: has no place to type an amount` |
| 47 | A Custom field "Rent" and a name "Rent" | one Expenses line, opening to its parts, each with its own source; the total is their sum | `retailPl: reads lines of one name as one` |
| 48 | "Rent" in Expenses and "Rent" in Other income (a Custom field) | two lines: only one half joins | `retailPl: reads lines of one name as one` |
| 49 | A person changes one part | that part says "Changed"; the others stay automatic | `RetailPL: opens a line of two sources to change one` |
| 50 | Typed 1,200.00 by check, and the bank has it 6 days later | counts once; the bank row is named under "Not counted" | `test_typed_and_bank_count_once` |
| 51 | Typed as "Other Cash", and a bank row of the same name and amount | both count: cash never reaches the bank | `test_other_cash_is_never_the_bank_row` |
| 52 | An old amount without "how paid" | pairs with the bank as it did | `test_typed_and_bank_count_once` |
| 53 | A month a person already changed, then a new expense | the changed figure is the automatic line's; the typed amount is beside it, as before | `test_a_changed_figure_and_a_typed_amount` |
| 54 | Every rule at once, on random stores | the statement is a hand count's, to the cent | `test_random_stores_against_a_hand_count` |

## The bank

| # | What happens | What is right | Test |
|---|---|---|---|
| 55 | A shop without money services opens Reconcile | its names, its other tags; no MSB daily book kinds, no Monthly P&L lines, no MT ACH, no returned check | `test_a_shop_is_offered_its_own_names` |
| 56 | A money services store without Retail | exactly what it had | `test_a_money_services_store_is_offered_what_it_had` |
| 57 | A store with both | both groups, each under its P&L's name | `test_both_businesses_are_offered_apart` |
| 58 | A row on a Retail name at a store with both | the Retail P&L; the Monthly P&L, its Transactions tab and its tally do not count it | `test_the_name_picked_decides_the_pl` |
| 59 | A row on a money services name there | the Monthly P&L only | `test_the_name_picked_decides_the_pl` |
| 59a | A Retail row on the Monthly P&L's month-end Tally | its own reason, "Retail P&L money, not money services": nothing is left unexplained | `test_a_shops_bill_from_the_shared_account_has_its_reason` |
| 60 | Bank charges at a store with both, and at a shop | once: the Monthly P&L; the Retail P&L at the shop | `test_bank_charges_are_counted_once` |
| 61 | "Fuel Bought" or "Lottery Commission" picked for a bank row | the fuel part, or the lottery's line, by the same rules as typed | `test_fuel_and_lottery_from_the_bank` |
| 62 | A name another store has | refused on a row and on a rule | `test_another_stores_name_is_refused` |
| 63 | A deleted name on a row or a new rule | refused; a row already on it keeps it, and shows it | `test_a_deleted_name_leaves_the_pickers` |
| 63a | A name deleted while a rule on it is being saved, new or changed | the rule is refused: none is left putting rows on a name nobody can pick | `test_a_name_deleted_while_its_rule_is_saved` |
| 64 | A rule that puts rows on a Retail name | tags at the next sync, as any rule | `test_a_rule_puts_rows_on_a_retail_name` |
| 65 | A row on a Retail name whose amount a typed check of the MSB daily book has | asks first, as for a Monthly P&L line: never in both | `test_a_retail_name_asks_about_a_typed_check` |

## Money services switched off, on, off again

| # | What happens | What is right | Test |
|---|---|---|---|
| 66 | Off | no MSB group, Monthly P&L, Categories, TV display, Returned checks: menu, page and bell | `navConfig: a shop without money services has no money services page` |
| 67 | On again | all of it back, with everything that was typed | `test_off_on_off_loses_nothing` |
| 68 | A store that bought the TV display | it keeps that page | `navConfig: a shop that bought the TV display keeps it` |
| 69 | Off, with bank rows on a money services name | named under "Not counted" with the reason; back on the Monthly P&L when on again | `test_rows_left_on_a_money_services_name` |
| 70 | Off, a bank row "RETURNED ITEM" | never asked "which returned check?": it takes a name of the store's | `test_no_returned_check_question` |
| 71 | Off, a rule that books on the MSB daily book, a Monthly P&L line or an ACH tag | waits: the row stays for a person; it works again when on. The bank's own rules know only its charges: they go on | `test_money_services_rules_wait` |
| 72 | Off, a check typed on the MSB daily book earlier has a bank row's amount | not matched, not asked: that book is closed | `test_the_closed_msb_book_is_not_asked` |
| 73 | The Daily book module off | the tab, the names, the Retail P&L: refused by the server too, for every role; the names leave Reconcile, their rules wait; on again all is back | `test_the_retail_module_off_closes_expenses` |
| 74 | The old "Check cashing & returned checks" switch, stored on or off | is not read; Money services alone decides | `test_returned_checks_follow_money_services` |
| 75 | A page of a money services store left open over the deploy | still shows Returned checks (goes in the next release) | `test_an_open_page_still_gets_the_old_switch` |

## Who may

| # | What happens | What is right | Test |
|---|---|---|---|
| 76 | Each box, alone, on every route | opens its own and nothing else | `test_each_box_opens_its_own_routes` |
| 77 | An Admin, nothing changed | sees, adds and edits expenses and names, the Retail P&L; no Delete until the superadmin turns it on | `test_an_admin_starts_without_delete` |
| 78 | The day of the deploy: whoever had the Monthly P&L's View or Edit | the Retail P&L and expenses the same way; whoever had it off has them off | `test_the_boxes_are_copied_once` |
| 79 | Whoever could delete a typed amount | may delete an expense, on the Admin's role too | `test_the_delete_box_moves` |
| 80 | A box taken away after that, then a restart | stays away | `test_the_boxes_are_copied_once` |
| 81 | A leftover `accountant` login, and the ready-made Accountant role | read the Retail P&L and the expenses, change nothing | `test_an_accountant_reads_only` |
| 82 | Money services off | the Monthly P&L's boxes are not the Admin's and not on the Roles page; on again they are | `test_the_msb_boxes_follow_money_services` |
| 82a | Money services off, an employee whose role has their boxes | they open nothing, on the server too, and the bell says nothing of them; what the role says is kept, and works again with the switch | `test_an_employees_msb_boxes_follow_money_services` |
| 82b | The switches cannot be read for a moment | a money services store keeps its own pages | `test_switches_that_cannot_be_read_close_no_money_services` |

## A store with both businesses

| # | What happens | What is right | Test |
|---|---|---|---|
| 83 | The Dashboard | a Monthly P&L card and a Retail P&L card, each by its own box | `test_both_businesses_have_both_cards` |
| 84 | Sales and Cash Purchases on the Retail Daily book | on the Retail P&L only: the Monthly P&L counts the MSB daily book alone, and so do its days | `test_the_retail_book_is_not_on_the_monthly_pl` |
| 85 | A money services store with no Retail days | its Monthly P&L is what it was, to the cent | `test_a_money_services_month_does_not_move` |
| 85a | The year-end tax pack of a shop | the Retail P&L month by month, every expense by its name, and a README of that one file; what its twelve rows add up to is the page's year | `test_a_shops_pack_is_its_retail_pl`, `test_the_file_says_each_line_as_the_page_does` |
| 85b | The pack of a money services store, and of one with both | what it had; with Retail, the Retail P&L beside it | `test_a_pack_has_the_files_of_each_business` |
| 85c | Somebody with Reports and not the Retail P&L's box | no Retail figure in the pack; at a shop no pack, and no card on Data export | `test_the_retail_file_needs_the_retail_pls_box`, `AdminDataExport: the tax pack says whose figures are in it, and a shop's asks for the Retail P&L's box` |
| 85d | The years a shop may pick | the ones with a Daily book day or an expense | `test_a_shops_years_are_its_own` |

## The day of the deploy

| # | What happens | What is right | Test |
|---|---|---|---|
| 86 | Names used in what was typed on the Retail P&L, in changed figures and in "don't count" | copied to Retail's list, used rows moved on them; no month's figure moves | `test_the_statement_is_the_same_after_the_move` |
| 87 | The store's own names nobody used yet | copied; the ready-made money services ones are not | `test_unused_names_are_copied` |
| 88 | Two old names that are one word ("Rent" built in, "rent" the store's own) | both stay, the second with a number: names never merge money | `test_a_clash_gets_a_number` |
| 89 | A shop's bank rows and rules on the old names, one's that had switched its money services off by itself too | moved on the new ones; a store with money services keeps its own | `test_a_shops_bank_rows_move` |
| 90 | An old name that means fuel or the lottery's commission | the built-in kind | `test_old_names_that_mean_a_kind` |
| 91 | An archived name with amounts on it | copied as deleted: the amounts keep the name, no picker has it | `test_an_archived_name_comes_as_deleted` |
| 92 | The migration run twice, and on an empty database | nothing more | `test_the_move_runs_once` |
| 93 | A new shop signs up, or the superadmin adds one | no list is given by itself; a store with money services gets what it got | `test_a_new_store_starts_with_its_lists` |
| 94 | What a shop picked out of the money services' lines (payroll, its taxes, card fees, licenses) | on the superadmin's lists for shops, to tick, near the top; a name he has already, or a list he emptied, is left alone; money services never gets them twice | `test_the_shops_lists_get_what_they_lacked`, `test_a_shops_names_money_services_has_lines_for` |
| 94a | A "Payroll" the superadmin made himself, with sub-categories | still given to a money services store, with them | `test_the_superadmins_own_payroll_with_parts_is_given` |
| 94b | The server from before the deploy, or one put back after it, saves an amount on an old name | named under "Not counted" and on the tab, where it takes one of the store's names; never counted under a guess | `test_a_name_that_is_not_the_stores_is_named_not_counted` |

## Left as it is, on purpose

- The month closed on the Monthly P&L keeps its saved figures. An open
  past month of a store with both businesses loses what the Retail
  Daily book put on it: that money is on the Retail P&L (owner,
  2026-12-30: two modules).
- A month whose Monthly P&L was saved while the Retail Daily book fed
  it, at a store with no MSB day that month, keeps the saved numbers in
  its boxes: a person can change them.
- A vendor's check on the bank is joined to its invoice on Money →
  Reconcile and counts nowhere itself: the invoice holds the cost
  (`api/Modules/Catalog/SCENARIOS.md` "The bank row that paid it"). Left
  unanswered, it counts nowhere either.
- Goods, fuel, the lottery's commission and bank charges cannot be
  renamed or deleted: the statement gives them their own place.
