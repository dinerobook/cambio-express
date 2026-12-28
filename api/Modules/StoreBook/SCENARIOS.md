# Ready-made payment types: every case

The register names a way of paying by a number only. **Every store
starts with the six usual Passport numbers set up** (owner, 2026-12-28:
"haar store k liya uper wala hi kardo but agar usko edit karna ho toh
kar sake aur delete ki permission ho toh delete bhi kar sake"), in
`READY_MADE` (`Services/payment_types.py`):

| Number | Name | Kind |
|---|---|---|
| 1 | Cash | Cash or check |
| 3 | Credit card | Credit or debit card |
| 4 | Debit card | Credit or debit card |
| 8 | EBT Food | EBT |
| 202 | Pump credit | Paid at the pump |
| 203 | Pump debit | Paid at the pump |

They are worked out on read: a store with no answer of its own for one
of these numbers has the ready-made one, and nothing is written into any
store. A store's own answer is a row, and so is "deleted" (`REMOVED`).
Any other number is still asked for, never guessed.

**A payment line of its own (EBT, House account, Loyalty rewards) is on
the Daily book while a number is on it.** Never by what the register
sent: a first version opened EBT with the first EBT money, and a day
sent again without it kept the old 12.50 beside the corrected card.

The last column names each test; `Page:` before one means the SPA test
file of that page. `tests/Modules/StoreBook/test_scenarios_table.py`
fails when one is not there.

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | A brand-new store, nothing from the register | The six are listed with their names and kinds; Cards says "3, 4", Gas POS cards "202, 203"; nothing was written | `test_a_new_store_has_the_six` |
| 1b | That store opens the Chart of accounts | Payments are ticked, "Add your store's departments" is what is left; never "Everything is set up" | `StoreBookAccounts: the steps send a new store to its departments, its payments ticked` |
| 1c | The same, for a person who may not add a department | It says what is left, without a button that leads them nowhere | `StoreBookAccounts: the steps give no button to a person who cannot add a department` |
| 2 | Its first day close comes with all six | Each amount is on its line, nothing is "not set up", the bell is quiet, the day is even | `test_the_first_day_close_lands_whole` |
| 3 | A store that takes no EBT | The EBT box is there with the register's 0.00, until it switches the line off or deletes 8 | `test_the_ebt_line_is_there_while_a_number_is_on_it` |
| 4 | The register sends EBT money | It is on the EBT line | `test_the_ebt_line_is_there_while_a_number_is_on_it` |
| 4b | The register sends that day again, the EBT now under 3 | EBT goes to 0, Cards takes it: never on both | `test_a_close_sent_again_without_ebt_empties_the_box` |
| 4c | `register_day_book` is off for the store | None of the six is there and nothing on its Daily book changes: it has no page to change one on | `test_a_store_without_the_register_feed_has_none_of_them` |
| 5 | The store switches the EBT line off | It stays off, its money is named on the day; switched on again, it is filled again | `test_a_store_that_switches_ebt_off_keeps_it_off` |
| 5a | It switches EBT off, then the register sends a filled day again | The day keeps its EBT while the register still says the same; changed, it leaves the line | `test_a_line_switched_off_keeps_only_what_the_register_still_says` |
| 5aa | It switches one of the register's extra lines off (pay-ins, safe loan, safe drop) | It is out of the store's count: the next take empties what the register put there, a typed figure stays | `test_switching_a_line_off_takes_back_what_the_register_put_there` |
| 5b | It adds a line of its own called EBT, or renames one so | Refused while the Daily book shows one: the same money would count twice | `test_a_second_line_named_ebt_is_refused` |
| 5c | It typed EBT on a line of its own before the register's day close was switched on | The built-in EBT stays off and the day names its money, until the store switches it on or its own line goes | `test_an_own_line_named_ebt_from_before_is_not_doubled` |
| 6 | The register uses a number that is not one of the six | "Not set up", on no line, and the bell asks | `test_a_number_never_set_goes_on_no_line`, `test_the_bell_counts_numbers_used_and_not_placed` |
| 7 | The store changes the kind of one (3 is a check here) | Its answer counts, for this store only; the log says from what to what | `test_a_store_changes_one_for_itself_only` |
| 7b | Days were taken before that first answer | They follow at once, also when it was only renamed before (a locked one when unlocked); a second change reaches a day when it is opened | `test_the_first_own_answer_moves_the_days_taken` |
| 8 | The store changes only the name | The kind stays, and an EBT line it switched off stays off | `test_a_new_name_keeps_the_kind_and_the_line` |
| 9 | Saved again exactly as it is | Nothing is written, nothing in the log | `test_saving_one_as_it_is_writes_nothing` |
| 10 | EBT Food is made "Other" (a gift card) | A line of its own; the EBT box goes | `test_ebt_made_a_gift_card_leaves_the_ebt_line` |
| 11 | The store set numbers before this rule | Its answers win; only the ones it never answered are filled in | `test_the_stores_own_answers_win` |
| 12 | One the register never sent is deleted | It goes and stays gone, also after other saves; a second delete finds nothing | `test_a_deleted_one_stays_gone` |
| 13 | The register sends a deleted number later | "Not set up", and the bell asks: never back to ready-made by itself | `test_a_deleted_one_the_register_sends_is_asked_for` |
| 13b | The store then says what that number is | The days that waited for it are filled at once | `test_answering_a_deleted_one_fills_the_days_that_waited` |
| 14 | A deleted number is added again by hand | Allowed, with any kind | `test_a_deleted_one_can_be_added_again` |
| 15 | One the register has sent is deleted | Refused: it would only come back | `test_one_the_register_sent_is_not_deleted` |
| 16 | Without the Delete box | Refused (403), no Delete on the page | `test_deleting_needs_the_box` |
| 16b | Each kind of person (Admin, Admin with Delete, no box, Daily book only, Chart of accounts, with its Delete) opens the page, saves, switches a line, deletes | Each only with its own box; refused, nothing changes | `test_who_may_do_what` |
| 16c | The register's switch (`register_day_book`) is off | The page is not there, for anyone | `test_the_register_switch_off_closes_the_page_for_everyone` |
| 16d | The Retail module is off | All of it is refused, the Admin's boxes too | `test_the_retail_module_off_closes_all_of_it` |
| 16e | The switch is off for a while, then on again | The day keeps its money and over / short, what the store had said is still there | `test_switched_off_and_on_again_nothing_is_lost` |
| 17 | "Add payment type" with one of the six | "In the list already": change it there | `test_adding_one_of_the_six_is_refused` |
| 18 | The fuel book's card money | The ready-made card and pump numbers are the jobber's; one made cash, or deleted, is not | `test_ready_made_card_numbers_are_the_jobbers` |
| 19 | A locked day | Its figures stay until it is unlocked | `test_a_locked_day_keeps_its_figures` |
| 19b | A payment line comes to the Daily book after a day was taken | That day has nothing to take: 0.00 is no news, a locked one asks for nothing | `test_a_line_that_comes_later_has_nothing_for_an_old_day` |
| 19bb | A number leaves a line that held 0.00 (a store without EBT deletes 8) | No news either: no "not taken" on a locked day, and the empty box goes | `test_a_number_that_leaves_a_line_is_no_news_for_an_old_day` |
| 19c | A day before the switch day | The register never touches it | `test_a_day_before_the_switch_is_never_pulled` |
| 20 | The store is purged | Its rows go, "deleted" ones too | `test_a_purged_store_keeps_none_of_them` |
| 21 | All six are deleted | The page says "No payment types yet" and offers Add | `StoreBookAccounts: payment types: an empty list is filled by hand` |
