# Fuel — who has the page: every case, and its test

The owner, 2026-12-28: "switch toh rakhna ha aur usko sub store k lya on
rakho ... agar kabhi off karna huwa kisi ko toh off kar sake q k sub
retail k pass gas nahi honta ha". The Fuel book is on by itself in every
Retail store; its switch stays, for a store with no pumps.

"Retail store" = Day close is on (`module_day_close`, "Module: Daily
book" on the superadmin store page): the Fuel page's rights are the
Daily book's. `tests/Modules/Fuel/test_scenarios_table.py`
fails when a test named here is gone.

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | A new convenience store, gas station or grocery; nobody touched a switch | Fuel is on: in the sidebar, the page opens, the Admin holds its boxes | `test_on_by_itself_in_every_retail_store` |
| 2 | A money services store (MSB), no Retail | off everywhere: not in the sidebar, every route a 404, no Fuel box to give anyone | `test_a_money_services_store_has_no_fuel` |
| 3 | An MSB store whose Day close is switched on, then off again | Fuel comes with it and goes with it | `test_fuel_comes_and_goes_with_day_close` |
| 4 | A Retail store with no pumps: Fuel switched off, on the superadmin store page | off for this store alone, at once; the shop next to it keeps it | `test_a_store_without_pumps_switches_it_off` |
| 5 | Switched off, then on again | what was typed is still there | `test_off_and_on_again_keeps_what_was_typed` |
| 6 | Switched on by hand at a store with no Day close | the switch is on, but the page needs the Daily book's View box, which that store's Admin has only with Day close: 403 until it is on too | `test_the_switch_wins_over_the_module` |
| 7 | "Back to the default" pressed | follows Day close again | `test_back_to_the_default_follows_day_close` |
| 8 | A live database: the stored row of the switch still says off, or there is no row | not read: rows 1 and 2 hold | `test_the_old_stored_default_is_not_read` |
| 9 | The superadmin's store page | shows the same on / off the store has, default and effective | `test_the_superadmin_page_says_what_the_store_has` |
| 10 | One store asked, or many at once | the same answer | `test_one_store_and_many_get_the_same_answer` |
| 11 | Retail with no fuel at all, left on | the Retail P&L is the same as with the switch off, its notes too; the page says "No fuel grades yet" | `test_no_pumps_changes_nothing_on_the_pl`, `FuelDay: sends a store with no grades to set them up` |
| 12 | The register sends fuel, no grade set up, fuel money on the Daily book | the P&L is the same as with the switch off: no note about a Fuel page nobody uses | `test_fuel_with_no_grade_set_up_keeps_the_pl` |
| 13 | Fuel bills typed or on the bank, no fuel invoice | cost is what was paid, as with the switch off; so is a month whose fuel cost a person changed | `test_typed_fuel_bills_keep_the_pl` |
| 14 | A person without the Daily book's View box | no Fuel page (403), whatever the switch says | `test_the_daily_books_box_still_decides` |
| 15 | An Employee as a store starts with | sees Fuel, its invoices and payments, as they see the Daily book; adds no grade | `test_an_employee_sees_it_with_the_daily_book` |
| 16 | The store's business type is changed | Fuel follows at once, like the rest of Retail | `test_a_changed_business_type_changes_it` |
| 17 | A business type nobody knows | the same answer as Day close | `test_an_unknown_business_type_goes_with_day_close` |
| 18 | The sidebar | the Fuel item needs the switch and the Daily book's View box | `navConfig: shows Fuel only with its switch and the Daily book's box` |
| 19 | The site's list of what we sell | Fuel no longer says "Ask us and we switch it on" | `Landing: says which modules are switched on by request` |
