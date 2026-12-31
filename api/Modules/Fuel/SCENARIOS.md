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
| 11 | Retail with no fuel at all, left on | the Retail P&L is the same as with the switch off, its notes too | `test_no_pumps_changes_nothing_on_the_pl` |
| 12 | The register sends fuel, nobody ever saved anything on the Fuel page, fuel money on the Daily book | the P&L is the same as with the switch off: no note about a Fuel page nobody uses | `test_fuel_with_no_grade_set_up_keeps_the_pl` |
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
| 17 | One box alone, each of the eight, on every one of the 17 Fuel routes (a Delete while the store's Admin holds it too) | it opens its own buttons (and View) and no other | `test_each_box_opens_its_own_buttons_and_no_other` |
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

## The grades every store starts with

The owner, 2026-12-29: "jese payment types already sub store mein bani
hui hongi wese hi fuel grade bhi banw huway hongay aur permission hongi
toh delete hongay warna toh srif edit". `READY_MADE`
(`Services/ready_grades.py`):

| Number | Name | Kind |
|---|---|---|
| 001 | Regular | tank |
| 002 | Plus | blend, 66% Regular + 34% Super |
| 003 | Super | tank |

Counted on 2026-12-29 in the register files we hold, three sets of them:
these three numbers are those three grades in each. Diesel is not among
them: one set sells it as 021, one store has none, so its number is
never guessed. It is "Not set up" until a person adds it.

They are shown, not written: the three become rows of the store with the
first thing it saves on Fuel (a figure, an invoice, a change of a
grade). Until then its P&L does not know the Fuel page (rows 11 to 13).

| # | What happens | What is right | Test |
|---|---|---|---|
| 36 | A new Retail store opens Grades and the day | the three are there, the day has their rows; looking writes nothing | `test_a_new_store_has_the_three_and_nothing_is_written` |
| 37 | The register's first fuel report | its gallons are on the three, Plus out of the two tanks; nothing is "not set up" | `test_the_registers_gallons_find_them` |
| 38 | The first stick is typed | the three are the store's own from then on, the figure on its grade; the page of somebody who opened it before still saves on the right one | `test_the_first_figure_makes_them_the_stores_own` |
| 60 | That old page, after Super became 004 and Diesel came as 003 (or a grade got another name) | refused, "The fuel grades changed. Open the page again."; never saved on Diesel | `test_an_old_page_never_saves_on_another_grade` |
| 39 | Only the notes, or a box emptied, or the register's own figure typed | nothing to keep of a grade: still ready-made | `test_nothing_typed_keeps_them_ready_made` |
| 40 | The first fuel invoice, then a correction of it | on the store's own Regular, once | `test_the_first_invoice_and_its_correction` |
| 41 | A refused first save (a grade twice, no gallons) | nothing is written | `test_a_refused_first_save_writes_nothing`, `test_the_services_take_the_same_ids_as_the_pages` |
| 42 | One is renamed, or gets another number, kind or mix | that one alone, in this store alone | `test_changing_one_changes_that_one_in_that_store` |
| 43 | Its popup is opened and saved with nothing changed | nothing is written, nothing in the audit log | `test_saving_one_unchanged_writes_nothing` |
| 44 | Diesel is added, also as the first thing done | four grades, the three beside it | `test_adding_one_more_keeps_the_three` |
| 45 | "Add grade" with 001, or the name Plus | "already": it is in the list, change it there | `test_adding_one_of_the_three_is_refused` |
| 46 | A new blend is mixed from two of them, the first thing done | from the store's own rows of those two | `test_a_first_blend_is_mixed_from_the_three` |
| 47 | Plus is deleted by someone with the Delete box | gone, also after the next save; the two tanks can go then | `test_a_deleted_one_does_not_come_back` |
| 48 | Delete without the box | refused; Edit still works | `test_without_the_delete_box_only_edit_works` |
| 49 | Regular is deleted while Plus is mixed from it, or one the register sells or that holds figures | refused; the page says why there is no Delete | `test_one_in_use_is_not_deleted`, `FuelGrades: says why a grade has no Delete, to who could delete` |
| 50 | All three are deleted | the list stays empty, the day says "No fuel grades yet", the P&L does not know the Fuel page; 001 added again is the only one | `test_all_deleted_stay_deleted`, `test_the_last_one_deleted_leaves_no_row_to_save_on`, `test_all_deleted_keeps_the_pl`, `FuelDay: sends a store with no grades to set them up` |
| 51 | The register sells a deleted number | "not set up", never back by itself | `test_a_deleted_one_the_register_sells_is_asked_for` |
| 52 | A store that had set up its own grades before, one or many | exactly those: nothing is added beside them | `test_a_store_with_its_own_grades_gets_none` |
| 53 | Two people save their first figure at the same moment | one set of the three, both figures kept | `test_two_first_saves_make_one_set` |
| 61 | One person adds Diesel while another deletes the last grade | Diesel alone, nothing left behind | `test_one_added_while_the_last_is_deleted_is_the_only_one` |
| 54 | Fuel is switched off and on | the same list | `test_off_and_on_keeps_the_list` |
| 55 | Random months: sticks, invoices, sales | every figure of the day and of the P&L is the same as in a store whose three grades a person made | `test_the_same_books_as_grades_made_by_hand` |
| 56 | The store is purged after its retention | its grades go, a "none here" too | `test_the_purge_takes_them` |
| 57 | On the day page: Super's box is typed while Regular's first save is on its way | what was typed stays, the cursor too, and is saved once on Super | `FuelDay: keeps what is being typed when the first save makes the grades the store's own`, `FuelDay: retries a refused row after another one's save changed the ids` |
| 58 | An invoice is opened on a page whose grade list is older than the invoice | its gallons and amounts are in the boxes | `FuelInvoices: reads the grades again before it opens an invoice on a grade it does not know`, `FuelInvoices: opens no empty invoice when the grades cannot be read again` |
| 59 | The grades are read again while the Edit popup or a new invoice is open, and have other ids now | nothing typed is lost, and a mix is never emptied by it | `FuelGrades: keeps a mix being typed when the grades are read again behind the popup`, `FuelInvoices: keeps a new invoice being typed when the grades are read again behind it` |
| 62 | On the day page a figure is typed, or its save was refused, and somebody gives that grade (a row of the store's own) another number or name | it stays on its own grade and is saved there | `FuelDay: keeps a typed figure on its grade when the numbers change`, `FuelDay: never puts a ready-made grade's figure on another that took its number` |
| 63 | The same, and the grade is gone, or it was a ready-made one that somebody else changed first | nobody can say which grade it is now: the page says "The fuel grades changed. Open the page again.", never "Saved", and asks before the day is left | `FuelDay: asks before leaving when a refused row's grade is gone`, `FuelDay: says so when the grade being typed on is changed by somebody else` |
| 64 | "Add invoice" is pressed while a clicked invoice is still opening | the new one stays; the other never opens over it | `FuelInvoices: never opens an invoice over a new one` |
| 65 | The register sends a number no grade here has ("1" for 001) | the Grades page names it and says to change the grade's number or add it; the Edit popup offers it too, and says that the days already in the book change with it | `FuelGrades: names a number the register sold that no grade has, and offers it on Edit` |
| 66 | The register's report lists a grade with 0 gallons and $0.00 | not sold: Plus can be deleted, a number nobody set up is not asked for | `test_a_grade_that_sold_nothing_holds_no_figure` |
| 67 | A save is refused because the grades changed; the person opens the tab again | it shows the grades as they are now | `FuelDay: reads the grades and the days afresh at the next opening after a refusal`, `FuelGrades: reads the grades afresh at the next opening after a refusal`, `FuelInvoices: reads the grades afresh at the next opening after a refusal` |
