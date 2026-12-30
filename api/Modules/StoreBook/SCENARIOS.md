# The Daily book's payment types and custom fields: every case

## Ready-made payment types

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
| 5c | It typed EBT on a line of its own before the register's day close was switched on | The built-in EBT stays off and the day names its money, until its own line is off, renamed or gone; to switch both on is refused | `test_an_own_line_named_ebt_from_before_is_not_doubled` |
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
| 16b | Each kind of person (Admin, Admin with Delete, no box, Daily book only, Chart of accounts, with its Delete) opens the page, saves, switches a line, deletes | Each only with its own box (a line is the Custom fields box's, below); refused, nothing changes | `test_who_may_do_what` |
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

## Custom fields (Chart of accounts)

What a store adds to its Daily book itself: a name, In or Out, and
whether the Retail P&L counts it. **The platform makes them while it
sets the store up; the store does not** (owner, 2026-12-29: "store walay
ko add line ki permission nahi do ... jab starting mein new store setup
karuga toh mein khud permission on kar k sub set kar duga"). They were
"Add line" and "Edit lines" on the Daily book before.

| # | What happens | What is right | Test |
|---|---|---|---|
| F1 | The update goes live | Nobody at any store holds the box, its Admin neither; every field and its money stay | `test_the_platform_turns_it_on_for_one_store_and_off_again` |
| F2 | The platform turns it on for one store, sets it up, turns it off | On: that store's Admin adds. Off again: the fields, their money and typing on them stay, adding and changing are refused | `test_the_platform_turns_it_on_for_one_store_and_off_again` |
| F2b | The Admin made a role with the box while it was on; it is turned off, and the role is given to one more person | Nobody wearing the role opens the fields, before or after; on again, the role has it as before. The same for a box on one person, and for every Retail Delete box (`tests/Core/test_retail_delete_box.py`). The Roles page and the store page do not draw or count it | `test_taken_back_from_the_admin_nobody_there_keeps_it`, `RolesAccess: is not counted among the areas of a role that has it`, `RolesAccess: reads as shut on the by-area tab`, `SuperadminStoreDrill: Roles lists each role closed, with how many hold it; open, who and what it opens` |
| F3 | Each kind of person (Admin with and without each box, no box, Daily book only, Chart of accounts, Custom fields, with its Delete, each while the Admin holds it and while not) sees, adds, switches, deletes; with the register's day close on and off | Each only with its own box, and only while the store's Admin holds it; Delete is a box apart; refused, nothing is made | `test_who_may_do_what_with_custom_fields` |
| F4 | The Retail module is off | All of it is refused, to the Admin and to anyone, with the boxes too | `test_the_retail_module_off_closes_custom_fields` |
| F5 | An Admin without the box gives it to a role | Refused by name; with it they may | `test_an_admin_without_the_box_gives_it_to_nobody` |
| F6 | A role saved before the box holds every Chart of accounts box | It does not hold this one | `test_a_role_saved_before_the_box_does_not_hold_it` |
| F7 | In or Out is said for a department without the box | It works: the department's own line is the register's money | `test_in_or_out_for_a_department_needs_no_custom_fields_box` |
| F8 | A brand-new store opens the tab | No field of its own, "No fields yet" on both cards and the next step; nothing was put in | `test_a_new_store_has_no_field_of_its_own`, `StoreBookLines: a new store is told the next step` |
| F9 | A field is added to In, one to Out | Each on its card and in the day's over / short | `test_a_field_is_on_its_card_and_in_the_days_count` |
| F9b | Minus money is typed in Out (a repair man gave some back) | Less went out: the day and the Retail P&L count it with its minus | `test_minus_money_in_out_lowers_what_went_out` |
| F10 | Its tick is on, or off | Sales or an expense on the Retail P&L, or on it nowhere | `test_the_tick_decides_what_the_retail_pl_counts`, `StoreBookLines: on In it is no sale once the person takes the tick off`, `StoreBookLines: on Out it is an expense only when the person says so` |
| F11 | The same money, ticked or not | Over / short is the same | `test_the_tick_never_moves_the_drawer` |
| F12 | The tick is changed later | The months before change too, and the form says so first | `test_a_changed_tick_reaches_the_months_before`, `StoreBookLines: renames a field, and says a changed tick reaches the months before` |
| F13 | Add is pressed with nothing chosen | It asks for In or Out and for a name, and puts the person on the first; nothing is chosen for them or sent | `StoreBookLines: asks where it goes and its name before anything is sent` |
| F14 | In is chosen, a name typed, then Out | The name stays, the tick is asked again for Out | `StoreBookLines: a change of mind to the other card asks its own question again` |
| F15 | A ready-made name is pressed, or typed by hand | The same field: its own kind of money (the owner's own is no sale) | `StoreBookLines: a ready-made one fills the form and keeps its own kind of money`, `StoreBookLines: a ready-made name typed by hand is the same as pressed` |
| F16 | Add is double-clicked, or sent twice, or with other capitals and spaces | One field; the second is refused by name | `StoreBookLines: a double click adds one`, `test_the_same_field_sent_twice_is_one` |
| F17 | A name that is switched off is added again | The first one comes back, never a second. The tick starts as that field had it, so no month before moves by itself; changed, the form says the months before change too | `StoreBookLines: a field switched off before comes back instead of a second one`, `StoreBookLines: one that comes back says it when its tick is changed`, `StoreBookLines: one the register fills comes back as it was, and nothing is asked`, `test_a_switched_off_name_is_still_taken` |
| F18 | A built-in name shown on that side ("Fuel sales" in In) is added, or given as a new name | Refused: the same money would be typed twice. In Spanish by the Spanish name too | `test_a_built_in_name_is_not_used_twice`, `StoreBookLines: a built-in name is refused as the person reads it` |
| F19 | A built-in name that is off, or of the other side | Free: it is other money | `test_a_name_that_is_not_shown_there_is_free` |
| F19b | A field called like a built-in one that is off, then either is switched on, or the field is moved to that side | One of the two shows at a time: the second is refused by name, with what to do, until the first is off or has another name; in Spanish by the Spanish name too. On the other side it is other money. Two that were both on before this rule stay as they are | `test_two_of_one_name_are_never_on_together`, `test_a_field_does_not_move_beside_a_built_in_one_of_its_name`, `test_one_of_that_name_on_the_other_side_is_no_hindrance`, `test_two_of_one_name_from_before_still_take_another_tick`, `StoreBookLines: are not on together: %s` |
| F19c | The store types House account (EBT, Loyalty rewards) on a field of its own; then a register number is given that kind on Payment types | The built-in line stays off, so the money is not on both; the day names it until the store's own is off | `test_a_payment_type_does_not_switch_on_a_second_one_of_its_name` |
| F19d | A payment type of its own kind, or a department put on In or Out, is called like a built-in line shown there ("Purchases") | Its line gets another name ("Purchases payments", "Purchases 2"); one of that name that is off stays off | `test_a_line_the_register_makes_takes_another_name`, `test_one_that_is_off_does_not_come_back_beside_a_built_in_one` |
| F20 | A field with money on old days is switched off | Those days keep it and its money, also when another box is typed there; a new day does not show it | `test_a_field_switched_off_keeps_the_days_that_have_money` |
| F21 | A field the register fills is switched off | It asks first and names the departments | `StoreBookLines: asks before a field the register fills goes off, naming its departments` |
| F22 | A field is renamed | Every day and the Retail P&L show the new name, the money stays | `test_a_new_name_is_on_every_day_and_keeps_the_money` |
| F23 | A field is deleted with money on a day, also minus money, or two days that add up to 0 | Refused; with only 0.00 on its days it goes, switched off or not | `test_only_an_empty_field_is_deleted` |
| F23b | Somebody types money on it at the moment it is deleted | The delete is refused as "in use"; the money stays | `test_money_typed_at_the_moment_of_the_delete_stops_it` |
| F23c | A payment type leaves its own line at that same moment | Its save goes through; the line with the money stays | `test_money_typed_as_a_payment_type_leaves_its_line` |
| F24 | Delete without its box | No Delete button, refused by the server | `StoreBookLines: deletes only an unused field, and only with the Delete box`, `test_who_may_do_what_with_custom_fields` |
| F25 | A field is added after a day was locked | The day's totals stay; typing there is refused until it is unlocked | `test_a_locked_day_keeps_its_figures_when_a_field_is_added` |
| F26 | The Chart of accounts is opened with each box, with the register's day close on and off | Only the tabs the person may use; one that is not theirs opens the first; nothing is asked of the server for a tab that is not there | `StoreBookAccounts: custom fields: the tab is there only for who holds its box`, `StoreBookAccounts: custom fields: without its box the link opens Departments and asks for nothing`, `StoreBookAccounts: custom fields: with only its box it is the one tab, and the departments are not asked for`, `StoreBookAccounts: custom fields: a store without the register's day close has only this tab` |
| F27 | The departments cannot be read, or the store's switches are not known yet | The Custom fields tab still opens | `StoreBookAccounts: custom fields: departments that cannot be read do not hide the tab`, `StoreBookAccounts: custom fields: the server's 404 leaves the tab when the switches are not known` |
| F28 | A department is changed and not saved, then the tab is looked at | The change is still there | `StoreBookAccounts: custom fields: a department not saved yet is still there after a look at the tab` |
| F29 | The sidebar | Chart of accounts is there in every Retail store for who holds the box, in no MSB store | `navConfig: with the Custom fields box it shows in every Retail store, only there` |
| F30 | The Daily book is opened, by anyone | No button adds or changes a field | `StoreBookDay.register: no field is added or changed on the Daily book, whoever looks` |
| F31 | The day names money on a line that is off | "Switch on" only with the box; the name alone without it | `StoreBookDay.register: is switched on where its money is named, and the day takes it`, `StoreBookDay.register: is only named to a person without the Custom fields box` |
| F32 | The day names a department on no line, to someone with only this box | No link to a page part they may not use | `StoreBookDay.register: a person with only the Custom fields box gets no link to place a department` |
| F32b | The Retail P&L says that lottery money counts as sales | Its link opens the Custom fields tab when it is the store's own field and the person holds the box, else the Departments | `RetailPL: money passed on that counts as sales: %s` |
| F33 | Two stores of one owner | Each has its own fields | `test_one_stores_fields_are_not_anothers` |
| F34 | A field is added, changed, switched off, deleted | Each is in the store's log by name | `test_adding_changing_and_deleting_a_field_is_in_the_log` |
| F35 | The store is purged | Its fields and their money go, another store's stay | `test_a_purged_store_leaves_no_field` |
