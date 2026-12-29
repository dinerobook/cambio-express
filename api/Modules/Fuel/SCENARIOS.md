# Fuel — who has the page, and who does what on it: every case, and its test

The owner, 2026-12-28: "switch toh rakhna ha aur usko sub store k lya on
rakho ... agar kabhi off karna huwa kisi ko toh off kar sake q k sub
retail k pass gas nahi honta ha". The Fuel book is on by itself in every
Retail store; its switch stays, for a store with no pumps.

"Retail store" = Day close is on (`module_day_close`, "Module: Daily
book" on the superadmin store page). `tests/Modules/Fuel/test_scenarios_table.py`
fails when a test named here is gone.

## Which store has it

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | A new convenience store, gas station or grocery; nobody touched a switch | Fuel is on: in the sidebar, the page opens, the Admin holds its boxes | `test_on_by_itself_in_every_retail_store` |
| 2 | A money services store (MSB), no Retail | off everywhere: not in the sidebar, every route a 404, no Fuel box to give anyone | `test_a_money_services_store_has_no_fuel` |
| 3 | An MSB store whose Day close is switched on, then off again | Fuel comes with it and goes with it | `test_fuel_comes_and_goes_with_day_close` |
| 4 | A Retail store with no pumps: Fuel switched off, on the superadmin store page | off for this store alone, at once; the shop next to it keeps it | `test_a_store_without_pumps_switches_it_off` |
| 5 | Switched off, then on again | what was typed is still there | `test_off_and_on_again_keeps_what_was_typed` |
| 6 | Switched on by hand at a store with no Day close | it opens there too: Fuel has boxes of its own and asks nothing of the Daily book | `test_the_switch_wins_over_the_module` |
| 7 | "Back to the default" pressed | follows Day close again | `test_back_to_the_default_follows_day_close` |
| 8 | A live database: the stored row of the switch still says off, or there is no row | not read: rows 1 and 2 hold | `test_the_old_stored_default_is_not_read` |
| 9 | The superadmin's store page | shows the same on / off the store has, default and effective | `test_the_superadmin_page_says_what_the_store_has` |
| 10 | One store asked, or many at once | the same answer | `test_one_store_and_many_get_the_same_answer` |
| 11 | Retail with no fuel at all, left on | the Retail P&L is the same as with the switch off, its notes too; the page says "No fuel grades yet" | `test_no_pumps_changes_nothing_on_the_pl`, `FuelDay: sends a store with no grades to set them up` |
| 12 | The register sends fuel, no grade set up, fuel money on the Daily book | the P&L is the same as with the switch off: no note about a Fuel page nobody uses | `test_fuel_with_no_grade_set_up_keeps_the_pl` |
| 13 | Fuel bills typed or on the bank, no fuel invoice | cost is what was paid, as with the switch off; so is a month whose fuel cost a person changed | `test_typed_fuel_bills_keep_the_pl` |
| 14 | The store's business type is changed | Fuel follows at once, like the rest of Retail | `test_a_changed_business_type_changes_it` |
| 15 | A business type nobody knows | the same answer as Day close | `test_an_unknown_business_type_goes_with_day_close` |
| 16 | The site's list of what we sell | Fuel no longer says "Ask us and we switch it on" | `Landing: says which modules are switched on by request` |

## Who sees and does what: the boxes on their role

The owner, 2026-12-28: "employee ko permission hongi toh dikhega nahi
hongi toh nahi dikhega ... uske role per jo jo permission hongi woo sub
dikhega". Until then Fuel had no box: it opened with the Daily book's.
Three rows on the Roles page, under Retail:

- **Fuel: gallons by day** (`fuel`). View: the Daily tab and the
  grades. Edit: type gallons, sticks and notes.
- **Fuel: invoices and payments** (`fuel_invoices`). View: both tabs,
  and the cost per gallon on the day. Create: an invoice, a payment, a fee.
  Edit: change an invoice or a card's fee, undo a payment. Delete: an
  invoice, a fee.
- **Fuel: grades** (`fuel_setup`). Edit: add or change a grade. Delete:
  a grade.

| # | What happens | What is right | Test |
|---|---|---|---|
| 17 | One box alone, each of the eight, on every one of the 17 Fuel routes | it opens its own buttons (and View) and no other | `test_each_box_opens_its_own_buttons_and_no_other` |
| 18 | A Fuel route is added | it is in that list, so it has a box | `test_every_fuel_route_is_in_the_list` |
| 19 | Every Daily book box, none of Fuel | no Fuel at all | `test_the_daily_books_boxes_open_no_fuel` |
| 20 | Every Fuel box, none of the Daily book | all of Fuel, no Daily book | `test_fuel_alone_opens_no_daily_book` |
| 21 | A role made on the Roles page with only Fuel, given to a person | that person sees Fuel and nothing else of Retail | `test_a_role_with_only_fuel_shows_only_fuel` |
| 22 | An Employee as a store starts with | sees the gallons and the grades; no invoice, payment or cost until the store ticks it, as for purchase invoices | `test_a_new_employee_sees_the_gallons_and_no_cost` |
| 23 | The day's "Delivered" of a person with no invoices box | the invoice's gallons, not its cost per gallon; the same after they save | `test_the_cost_per_gallon_needs_the_invoices_box` |
| 24 | The store's Admin | every box but the three Deletes, which the platform turns on | `test_the_admin_holds_them_all_but_the_deletes` |
| 25 | The switch is off, the person holds every box | every route a 404 | `test_no_box_helps_while_the_switch_is_off` |
| 26 | The Roles page of a store with the switch on, then off | the rows are offered, then not | `test_the_roles_page_offers_the_boxes_with_the_switch` |
| 27 | A role, a person or an Employee row saved before the boxes | who typed on the Daily book keeps all of Fuel but the deletes; who only looked keeps the gallons; what was off stays off; who could delete an invoice still sees it | `test_nobody_loses_or_gains_the_day_the_boxes_arrive` |
| 28 | The next start of the server | copied once: what the store changed since stays | `test_the_boxes_are_copied_once` |
| 29 | A store whose Admin the platform closed the Daily book to | that Admin's Fuel stays closed the same way | `test_an_admin_the_platform_closed_it_to_stays_closed` |
| 30 | The sidebar | Fuel shows with the switch and any of its boxes, and opens the first tab the person may see | `navConfig: shows Fuel with its switch and any of its own boxes, on the first tab they open`, `navConfig: keeps the trail of a Fuel page for someone who cannot open the day` |
| 31 | The tabs of the page | only those the person may open | `FuelTabs: %j sees %j` |
| 32 | The buttons of Invoices and Payments | each with its own box | `FuelInvoices: shows the buttons of the boxes held: %j`, `FuelInvoices: lets someone who may only add save a new one`, `FuelPayments: shows the buttons of the boxes held: %j` |
| 33 | The day, seen with View alone | every box is read only | `FuelDay: is read only for someone who may only view the book` |
| 34 | The Roles page | three rows of Fuel, each with only the boxes that do something | `PermissionMatrixTable: gives Fuel its own rows, apart from the Daily book` |
| 35 | Someone whose role has Fuel and no Dashboard signs in | lands on Fuel, the first page of their sidebar, not on "You don't have access"; with the switch off, on their profile | `Gate: lands someone with no dashboard, %s, on their first page` |
