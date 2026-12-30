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

# Cash purchases: every case

Vendors paid from the register's cash (owner, 2026-12-29). The cashier
rings a paid out on the register, and the vendor's invoice is saved as
paid "Cash", "Register cash": the same money, said twice. The rule is in
`Services/cash_purchases.py`; the box is never locked. A test with its
own notebook does the same by chance on random stores, the Retail P&L
and its changed figures beside it
(`test_a_random_book_is_what_the_notebook_says`, `VERIFY_SEEDS=0-200`
runs more). What the Retail P&L makes of them: the table after this one.

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | Register and invoices: none / 1,151, 1,151 / 1,151, 1,200 / 1,151, 1,000 / 1,151 | 1,151, 1,151, 1,200, 1,151: the larger, never the two added | `test_the_same_money_said_twice_is_never_added` |
| 2 | An invoice of yesterday, paid from the register today | In today's box by itself, with its figure under it | `test_an_invoice_paid_from_the_register_fills_the_day_it_was_paid` `StoreBookDay.register: shows the invoices paid in cash under the box that holds them` |
| 3 | Paid by check, bank or other cash, or not paid yet | Not in the Daily book, no figure, no sheet made | `test_paid_any_other_way_is_not_in_the_daily_book` |
| 4 | Not verified yet | In the box all the same: the cash left the drawer | `test_verified_or_not_the_cash_left_the_drawer` |
| 5 | Several on one day; several paid at once; the payment undone | Added up; gone again | `test_several_on_one_day_add_up` `test_several_paid_at_once_and_undone` |
| 6 | Its total or its paid day is corrected | The box follows, on both days | `test_a_corrected_total_and_another_day_move_with_the_invoice` |
| 7 | It was a check after all, is made open again, deleted | Its money leaves; a sheet nothing else is on goes too | `test_not_from_the_register_after_all_empties_the_box` `test_no_sheet_is_made_by_an_invoice_that_leaves` |
| 7b | The same, and the sheet holds more: a closing cash, a note, a figure on the store's own line | The sheet stays with it | `test_what_else_is_on_a_sheet_stays_when_its_invoice_goes` `test_a_figure_on_the_stores_own_line_is_somebodys_day` |
| 8 | Saved again as it was | Nothing moves | `test_saved_again_as_it_was_changes_nothing` |
| 9 | The vendor gave cash back | Comes off; alone it is a minus | `test_a_vendor_who_gives_cash_back_takes_it_off` |
| 10 | A person typed a number, 0 too, before or after the invoice, also the very number the invoices came to by then | It stays, whatever comes; both figures stand under it, each with "Use" | `test_a_number_a_person_typed_stays` `test_typed_before_the_invoice_it_stays_too` `StoreBookDay.register: a number somebody typed differs from both, and either can be taken` |
| 11 | The box is emptied | It takes what comes by itself, and follows again | `test_a_number_a_person_typed_stays` `test_an_emptied_box_takes_the_registers_figure_back` `StoreBookDay.register: emptied it takes what comes by itself; a 0 is typed, also before anything came` |
| 12 | "Use" beside the invoices' figure | It follows them again | `test_the_invoices_figure_taken_with_use_follows_them_again` |
| 13 | "Use" beside the register's smaller figure | A person's choice, it stays | `test_the_registers_smaller_figure_taken_by_a_person_stays` `test_restore_puts_the_registers_figure_and_keeps_it` `test_the_registers_zero_taken_beside_an_invoice_is_a_persons_choice` |
| 13b | "Use" beside $0.00, with nothing else on the day | The box is empty, not a typed 0: what comes later fills it | `test_the_registers_zero_taken_with_use_is_an_empty_box` `StoreBookDay.register: taking $0.00 is a typed 0 only where something else would be there by itself` |
| 14 | The register's day close comes after the invoice, or before it | The larger, either way; the register's own figure stays on record | `test_the_invoice_first_then_the_register` `test_the_register_first_then_the_invoice` `StoreBookDay.register: the larger of the two is there by itself: the other is no change of a person's` `StoreBookDay.register: the same where the invoices are the larger` |
| 15 | The register sends its day again | A typed number stays | `test_a_second_day_close_keeps_what_a_person_typed` |
| 16 | A day the register does not fill (before the switch-on date) | The invoices alone | `test_a_day_the_register_does_not_fill_hears_only_the_invoices` |
| 16b | The register's switch is turned off after it filled a day | What it rang is on record: still the larger of the two | `test_what_the_register_said_is_known_after_it_is_switched_off` |
| 16c | The box is emptied while the switch is off | Empty, or the invoices'; the old register figure comes back only with its next day close | `test_a_box_emptied_with_the_register_off_does_not_bring_its_figure_back` |
| 17 | The day is locked | It does not move, and says what the invoices are | `test_a_locked_day_does_not_move` `StoreBookDay.register: a locked day says what the invoices are, and takes nothing` |
| 18 | It is unlocked | It takes what it missed; a number somebody typed, 0 too, stays | `test_an_empty_box_fills_when_its_day_is_unlocked` `test_a_locked_day_does_not_move` `test_a_zero_typed_before_the_lock_is_still_a_zero_after_it` `test_a_number_typed_before_the_lock_is_the_days_after_it` |
| 19 | A typed number, not 0 | Is no "typed 0" on the page | `test_a_typed_zero_is_only_a_zero_on_the_page` |
| 20 | An invoice from before 2026-12-29 | Its figure stands beside the box; "Use" takes it | `test_an_invoice_saved_before_this_shows_and_waits_for_a_person` `test_the_day_answers_one_dated_as_the_invoice_when_no_paid_day_was_kept` |
| 20c | A number typed before 2026-12-29 | The update of the database notes whose it is; no figure changes | `test_a_number_somebody_typed_is_noted_and_nothing_moves` |
| 20b | A day from before 2026-12-29 holds the register's figure alone, and the register sends it again, or its invoice is corrected | Nobody typed that number: the box takes the larger | `test_a_day_from_before_this_follows_when_the_register_sends_it_again` |
| 21 | The Daily book is off for the store | No sheet is made | `test_a_store_without_the_daily_book_gets_no_sheet` |
| 21b | The store switched the line off (it has one of its own for it, say) | Nothing is put on it, so nothing counts twice; a day filled before that still follows its invoices | `test_a_line_the_store_switched_off_gets_nothing` `test_a_day_filled_before_the_line_went_off_still_follows` |
| 21f | The line is switched on again | Every day takes what it missed; a locked one when it is unlocked, a typed number stays | `test_the_line_switched_on_again_takes_what_its_days_missed` `test_a_year_of_missed_days_asks_a_few_questions_a_day` |
| 21c | Only an invoice is on a day nobody opened | The next day's "previous closing" and carried lines pass it over, in one question however many there are | `test_a_day_only_an_invoice_made_is_not_the_day_before` `test_the_day_before_is_one_question_however_many_invoices` |
| 21e | Somebody typed on that day, or closed it; or the register paid out on it | It is the day before, like any other | `test_a_day_somebody_closed_or_typed_on_is_the_day_before` `test_a_day_of_the_registers_paid_out_alone_is_the_day_before` `test_a_day_opened_and_left_empty_is_the_day_before` |
| 21d | A person and the register, or an invoice, write on one day at once | One waits for the other | `test_two_people_on_one_day_wait_for_each_other` |
| 22 | Saved by a person without the Daily book's boxes | In the box all the same; the audit log names the person and the day | `test_the_book_follows_whoever_saved_the_invoice` `test_every_day_it_changed_is_in_the_audit_log` `test_a_day_that_did_not_change_is_not_in_the_audit_log` |
| 23 | Another store's invoice | Not here | `test_another_stores_invoice_is_not_in_this_book` |
| 24 | Its name, also in Spanish | "Cash purchases"; the invoices' page stays "Purchases" | `test_the_line_is_called_cash_purchases` `StoreBookDay.register: reads in Spanish` |

# Every invoice is on the Retail P&L once

`RetailPL/Services/invoices.py` says on which line an invoice's money
is. A figure somebody changed on one of those lines is what they said,
and **never more than what the line comes to by itself now and what they
had put on top of it** (`figures.py`, `_counting`). Below, what an
invoice may do after a day was locked, or after a figure was changed;
`tests/Modules/RetailPL/test_invoice_once.py`.

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | "Vendor invoices" was changed to 160.00 with two in it, 100.00 and 50.00. The 100.00 turns out to be paid from the register | 60.00 (the 50.00 and the 10.00 put on top) + 100.00 on Cash purchases: still 160.00 | `test_money_that_leaves_a_changed_figure_comes_off_it_once` |
| 2 | The other way round; a line marked for store use, or the mark taken off; its total corrected; paid by check | The same sentence: what the line has now and the 10.00 on top | `test_money_that_leaves_a_changed_figure_comes_off_it_once` `test_a_mark_taken_off_leaves_the_changed_store_use` `test_a_changed_store_use_is_never_more_than_its_line_either` |
| 2b | A wrong invoice of 100.00: the figure is changed to 80.00, or to 120.00, and the invoice corrected to the same after it | 80.00, and 120.00: the figure was right already | `test_the_figure_first_and_the_invoice_after` |
| 2c | The figure was made less than the line, and an invoice leaves | As it was said, and never more than the line has | `test_a_figure_made_less_is_never_more_than_its_line` `test_nothing_said_stays_nothing` |
| 2d | The register paid 200.00 out and Cash purchases was changed to 250.00; then the invoice of it is entered: 100.00 goods, 100.00 for store use | 150.00 and 100.00: still 250.00, the same money | `test_a_days_cash_that_turns_out_to_be_bags_leaves_the_figure` `test_the_register_paid_it_and_the_paper_says_so_later` |
| 2e | The register paid 100.00 out and Cash purchases was changed to 120.00; the invoice beside it was a check, or December's | 120.00 stays (the line has its 100.00 still) and the invoice counts on its own line; where the register rang less than the invoice, the difference leaves | `test_a_day_whose_cash_stays_keeps_the_figure` `test_what_the_register_did_not_pay_leaves_with_the_invoice` `test_on_a_day_whose_box_says_less_it_is_on_that_line_only` |
| 2f | Paid on another day of the month; both lines were changed; ten things one after the other | The same sentence each time | `test_paid_on_another_day_it_is_on_the_line_still` `test_a_line_a_person_changed_takes_nothing_new` `test_whatever_happens_next_it_is_the_line_and_what_was_put_on_top` |
| 4 | An invoice that was there, but not on that line or in that month, comes to it | New money: the changed figure stays as it was said, the automatic amount beside it is more | `test_money_that_was_never_in_a_changed_figure_takes_nothing_off_it` |
| 5 | The last invoice leaves the line, or the only one is deleted | What was put on top of it stays, changed or taken back like any other; with nothing on top the figure is named under "Not counted" | `test_the_last_invoice_gone_the_rest_of_the_figure_stays` `test_the_only_invoice_deleted_what_was_put_on_top_stays` `test_what_was_put_on_top_of_store_use_stays_an_expense` `test_the_whole_figure_gone_it_is_named` |
| 6 | An invoice of October, whose figure was changed, is paid from the register in November | It leaves October and is November's; the same when its date is corrected | `test_paid_in_another_month_it_leaves_the_changed_one` `test_register_cash_of_another_month_leaves_the_changed_one` `test_given_a_date_in_another_month_it_leaves_the_changed_one` |
| 7 | A vendor's credit leaves the line; a month of credits only, with a figure below zero | The line comes to more, like with a new invoice: the figure stays, the automatic amount beside it says so. With nothing at all on the line it is named under "Not counted" | `test_a_credit_that_leaves_is_more_on_the_line_and_the_figure_stays` `test_a_month_of_credits_with_a_figure_below_zero` |
| 7b | The figure is changed from 100.00 to 120.00, the invoice corrected to 120.00 after it, and then paid another way | 20.00 stays here and 120.00 is on the other line. The 20.00 was put on top, and nobody can tell from the lines that the invoice has it now; "Automatic: $0.00" stands beside it, and the person takes the figure back. Known and left so (2026-12-30): every rule that followed the invoice for it counted money twice elsewhere | `test_what_was_put_on_top_is_the_persons_to_take_back` |
| 8 | The payment is undone; the invoice is deleted | As before; its money is gone from the figure too | `test_an_undone_payment_and_a_deleted_paper` |
| 9 | A figure from before 2026-12-29 | Nobody noted what its line came to: it stays as it was said | `test_a_figure_from_before_is_named_when_its_line_is_empty` `test_a_figure_from_before_does_not_hide_that_its_line_is_less` `test_what_a_changed_line_came_to_is_kept` |
| 10 | Paid from the register on a day already locked | The sheet stays, the statement counts it and names the day; no loss of it in over / short | `test_paid_from_the_register_on_a_day_already_locked` |
| 11 | An invoice leaves a locked day, or goes to the next | Counted where it is now, not twice | `test_a_day_locked_with_an_invoice_that_left_it` `test_a_changed_figure_knows_what_a_locked_day_comes_to` |
| 12 | The number on the locked day was typed | It is the day's | `test_a_number_typed_on_a_locked_day_is_the_days` |
| 13 | An invoice from before the box followed | Counted once, its day named | `test_an_invoice_from_before_the_box_followed_is_counted_once` |
| 14 | The store switched the line off | Nothing of a day that is empty there; a day that has money goes on | `test_a_line_switched_off_is_the_stores_own_word` |
| 15 | An invoice alone on a day | No day the store kept, on this statement or the Monthly P&L: figures typed for a month stay. The register's own paid out is one | `test_an_invoice_alone_is_no_day_in_the_book` `test_what_the_register_paid_out_is_a_day_in_the_book` `test_an_invoice_alone_does_not_empty_a_saved_month` `test_a_month_of_invoices_alone_is_not_on_the_list` |
| 16 | A day whose cash comes to nothing: 120.00 paid, 120.00 given back | Its bags are an expense all the same | `test_a_day_whose_cash_comes_to_nothing_still_has_its_bags` |

# A department's new name on its own line

"In" / "Out" on the Chart of accounts puts a department on a line called
by its name. Given another name later, the line had stayed as it was
(the owner's report, 2026-12-29). The rule is `follow_name` in
`Services/department_line.py`; nothing new is stored for it.

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | The department gets a new name | Its line has it too, on every day of the Daily book | `test_a_departments_line_takes_its_new_name` `test_the_day_shows_a_departments_new_name` |
| 2 | Somebody gave the line another name | Theirs stays | `test_a_name_somebody_else_gave_the_line_stays` |
| 3 | Another department, a payment type or a whole type is on the line too | It is not only this one's: the name stays | `test_a_line_that_is_not_only_its_keeps_its_name` |
| 4 | A line made by hand is called the same, and the department is not on it | Not the department's: the name stays | `test_a_line_typed_by_hand_is_not_the_departments` |
| 5 | Another line has the new name already | It gets a number, "Empties 2", and loses it with the next name | `test_a_new_name_another_line_has_gets_a_number` |
| 5b | A person called the line "Scratch 20" | Theirs: no other line has the plain name, so the number was never given for that | `test_a_persons_own_number_in_a_name_stays` |
| 6 | The department went from In to Out since | The In line takes the name too: its older days show there, and "In" finds it again | `test_the_line_it_was_on_before_takes_the_name_too` |
