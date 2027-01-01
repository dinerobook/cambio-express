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
| 3 | Credit Card | Credit or debit card |
| 4 | Debit Card | Credit or debit card |
| 8 | EBT Food | EBT |
| 202 | Pump Credit | Paid at the pump |
| 203 | Pump Debit | Paid at the pump |

They are worked out on read: a store with no answer of its own for one
of these numbers has the ready-made one, and nothing is written into any
store. A store's own answer is a row, and so is "deleted" (`REMOVED`).
Any other number is still asked for, never guessed.

**A payment line of its own (EBT, House Account, Loyalty Rewards) is on
the Daily book while a number is on it.** Never by what the register
sent: a first version opened EBT with the first EBT money, and a day
sent again without it kept the old 12.50 beside the corrected card.

The last column names each test; `Page:` before one means the SPA test
file of that page. `tests/Modules/StoreBook/test_scenarios_table.py`
fails when one is not there.

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | A brand-new store, nothing from the register | The six are listed with their names and kinds; Cards says "3, 4", Gas POS Cards "202, 203"; nothing was written | `test_a_new_store_has_the_six` |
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
| 5c | It typed EBT on a line of its own before the register's day close was switched on | The built-in EBT stays off and the day names its money, until its own line is deleted or renamed; to switch both on is refused | `test_an_own_line_named_ebt_from_before_is_not_doubled` |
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
| 16c | The register's switch (`register_day_book`) is off | Departments and Payment types are not there, for anyone | `test_the_register_switch_off_closes_the_page_for_everyone` |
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

# Cash Purchases: every case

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
| 21b | The store switched the line off (it has one of its own for it, say) | Nothing is put on it, so nothing counts twice; a day filled before that still follows its invoices, also when the register takes back the figure it put there | `test_a_line_the_store_switched_off_gets_nothing` `test_a_day_filled_before_the_line_went_off_still_follows` `test_a_line_that_went_off_keeps_no_figure_the_register_took_back` |
| 21f | The line is switched on again | Every day takes what it missed; a locked one when it is unlocked, a typed number stays | `test_the_line_switched_on_again_takes_what_its_days_missed` `test_a_year_of_missed_days_asks_a_few_questions_a_day` |
| 21c | Only an invoice is on a day nobody opened | The next day's "previous closing" and carried lines pass it over, in one question however many there are | `test_a_day_only_an_invoice_made_is_not_the_day_before` `test_the_day_before_is_one_question_however_many_invoices` |
| 21e | Somebody typed on that day, or closed it; or the register paid out on it | It is the day before, like any other | `test_a_day_somebody_closed_or_typed_on_is_the_day_before` `test_a_day_of_the_registers_paid_out_alone_is_the_day_before` `test_a_day_opened_and_left_empty_is_the_day_before` |
| 21d | A person and the register, or an invoice, write on one day at once | One waits for the other | `test_two_people_on_one_day_wait_for_each_other` |
| 22 | Saved by a person without the Daily book's boxes | In the box all the same; the audit log names the person and the day | `test_the_book_follows_whoever_saved_the_invoice` `test_every_day_it_changed_is_in_the_audit_log` `test_a_day_that_did_not_change_is_not_in_the_audit_log` |
| 23 | Another store's invoice | Not here | `test_another_stores_invoice_is_not_in_this_book` |
| 24 | Its name, also in Spanish | "Cash Purchases"; the invoices' page stays "Purchases" | `test_the_line_is_called_cash_purchases` `StoreBookDay.register: reads in Spanish` |

# Every invoice is on the Retail P&L once

`RetailPL/Services/invoices.py` says on which line an invoice's money
is. A figure somebody changed on one of those lines is what they said,
and **never more than what the line comes to by itself now and what they
had put on top of it** (`figures.py`, `_counting`). Below, what an
invoice may do after a day was locked, or after a figure was changed;
`tests/Modules/RetailPL/test_invoice_once.py`.

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | "Vendor invoices" was changed to 160.00 with two in it, 100.00 and 50.00. The 100.00 turns out to be paid from the register | 60.00 (the 50.00 and the 10.00 put on top) + 100.00 on Cash Purchases: still 160.00 | `test_money_that_leaves_a_changed_figure_comes_off_it_once` |
| 2 | The other way round; a line marked for store use, or the mark taken off; its total corrected; paid by check | The same sentence: what the line has now and the 10.00 on top | `test_money_that_leaves_a_changed_figure_comes_off_it_once` `test_a_mark_taken_off_leaves_the_changed_store_use` `test_a_changed_store_use_is_never_more_than_its_line_either` |
| 2b | A wrong invoice of 100.00: the figure is changed to 80.00, or to 120.00, and the invoice corrected to the same after it | 80.00, and 120.00: the figure was right already | `test_the_figure_first_and_the_invoice_after` |
| 2c | The figure was made less than the line, and an invoice leaves | As it was said, and never more than the line has | `test_a_figure_made_less_is_never_more_than_its_line` `test_nothing_said_stays_nothing` |
| 2d | The register paid 200.00 out and Cash Purchases was changed to 250.00; then the invoice of it is entered: 100.00 goods, 100.00 for store use | 150.00 and 100.00: still 250.00, the same money | `test_a_days_cash_that_turns_out_to_be_bags_leaves_the_figure` `test_the_register_paid_it_and_the_paper_says_so_later` |
| 2e | The register paid 100.00 out and Cash Purchases was changed to 120.00; the invoice beside it was a check, or December's | 120.00 stays (the line has its 100.00 still) and the invoice counts on its own line; where the register rang less than the invoice, the difference leaves | `test_a_day_whose_cash_stays_keeps_the_figure` `test_what_the_register_did_not_pay_leaves_with_the_invoice` `test_on_a_day_whose_box_says_less_it_is_on_that_line_only` |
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
| 15 | An invoice alone on a day | No day the store kept. The register's own paid out is one. The Monthly P&L never reads this book | `test_an_invoice_alone_is_no_day_in_the_book` `test_what_the_register_paid_out_is_a_day_in_the_book` `test_the_retail_book_is_not_on_the_monthly_pl` |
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
| F3 | Each kind of person (Admin with and without each box, no box, Daily book only, Chart of accounts, Custom fields, with its Delete, each while the Admin holds it and while not) sees, adds, switches a built-in one, deletes; with the register's day close on and off | Each only with its own box, and only while the store's Admin holds it; Delete is a box apart; refused, nothing is made | `test_who_may_do_what_with_custom_fields` |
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
| F17 | A name that was deleted while it had money is added again on the same card | The first one comes back with its old days, never a second. The tick starts as that field had it, so no month before moves by itself; changed, the form says the months before change too | `test_a_deleted_name_comes_back_with_its_days`, `test_one_that_comes_back_may_take_another_tick`, `StoreBookLines: a deleted field comes back instead of a second one`, `StoreBookLines: one that comes back says it when its tick is changed`, `StoreBookLines: one made for a department type comes back as it was, and nothing is asked` |
| F17b | A deleted name is added on the other card | A field of its own: it is other money. The old days keep the deleted one where it was | `test_a_deleted_name_on_the_other_card_is_a_new_field` |
| F17c | Another field is given a deleted name of its card, or is moved to that card | Refused, with what to do (Add field brings the old one back): the old days would show two of one name | `test_a_deleted_name_is_not_given_to_another_field` |
| F17d | A ready-made field is deleted | It is offered again under Add field, and comes back when pressed | `test_a_deleted_ready_made_field_is_offered_again` |
| F17e | A deleted field is edited from a page that was open before, or deleted a second time | Not found; it stays deleted | `test_a_deleted_field_is_not_there_to_change` |
| F18 | A built-in name shown on that side ("Fuel Sales" in In) is added, or given as a new name | Refused: the same money would be typed twice. In Spanish by the Spanish name too | `test_a_built_in_name_is_not_used_twice`, `StoreBookLines: a built-in name is refused as the person reads it` |
| F19 | A built-in name that is off, or of the other side | Free: it is other money | `test_a_name_that_is_not_shown_there_is_free` |
| F19b | A field called like a built-in one that is off, then the built-in one is switched on, or the field is moved to that side | One of the two shows at a time: the second is refused by name, with what to do, until the store's own is deleted (or has another name: from then on it is other money); in Spanish by the Spanish name too. On the other side it is other money. Two that were both on before this rule stay as they are | `test_two_of_one_name_are_never_on_together`, `test_a_field_does_not_move_beside_a_built_in_one_of_its_name`, `test_one_of_that_name_on_the_other_side_is_no_hindrance`, `test_two_of_one_name_from_before_still_take_another_tick`, `StoreBookLines: are not on together` |
| F19c | The store types House Account (EBT, Loyalty Rewards) on a field of its own; then a register number is given that kind on Payment types | The built-in line stays off, so the money is not on both; the day names it until the store's own is deleted | `test_a_payment_type_does_not_switch_on_a_second_one_of_its_name` |
| F19c1 | That field of the store's own (or a Safe Drop, a Cash Purchases) has money on an open day and is deleted; the built-in line comes on, and the register or a vendor's cash invoice has the same money for that day | On that day the deleted one is that line (`stand_ins`): the built-in one is not shown or filled, over / short and the Retail P&L do not move, nothing is said to be missing. The register sends the day again, or an invoice comes later: the money is still there once. Every other day has the built-in line | `test_money_typed_on_a_deleted_field_is_not_filled_beside_it`, `test_typed_on_a_field_of_its_name_deleted_since_it_is_not_put_here_too`, `test_a_day_sent_again_does_not_fill_the_line_beside_a_deleted_field`, `test_a_random_book_has_its_money_once` |
| F19c3 | The register, or the invoices, say another amount than the one typed there | It stands under the box of the deleted one, as under any: red, with Use, and the day says one is changed by hand. It is never put in the box by itself: that is a person's number | `test_another_amount_shows_under_the_deleted_field`, `test_invoices_of_another_amount_show_under_the_deleted_field`, `StoreBookDay.register: a deleted field that holds the cash purchases shows the invoices` |
| F19c4 | The money is taken off the deleted one | It leaves the day for good and the built-in line is there at once with what the person said: emptied, it takes the register's or the invoices' figure; a 0 typed stays 0, and so does the register's 0.00 taken with Use where an invoice would be there by itself | `test_the_money_taken_off_a_deleted_field_is_the_built_in_ones`, `test_the_registers_0_used_on_a_deleted_field_gives_the_day_back`, `test_the_registers_0_used_beside_an_invoice_is_a_0_typed`, `test_emptied_the_invoice_goes_on_the_line_at_once` |
| F19c5 | A day has money on both, from a time when both were on | Both stay, each a line of its own, and follow what they followed, also with a 0 typed on the built-in one. The built-in one emptied, or its invoice taken back, the day keeps the deleted one alone from then on; that one emptied, the built-in one alone | `test_a_day_with_money_on_both_keeps_both_until_one_is_emptied`, `test_emptied_beside_the_same_money_on_a_deleted_field_it_stays_empty`, `test_a_day_with_money_on_both_loses_the_built_in_one_once_it_is_0` |
| F19c13 | The deleted one is emptied on one computer; another, still showing it, types on it | Both are on the day, in sight, each to be emptied | `test_typed_on_a_deleted_field_from_a_page_open_before_is_in_sight` |
| F19c6 | The register had filled the deleted one (a payment type was on it), no person | The deleted one is the line until the day takes its next figures: then the register's leaves that box and is on the built-in line in the same take. On a locked day, or with the feed off, it stays where it is. An invoice of the same money is there once at every moment | `test_the_registers_own_figure_on_a_deleted_field_hides_nothing`, `test_the_registers_own_figure_on_a_deleted_field_and_its_invoice` |
| F19c7 | The built-in line is still off | The same: the register's figure stands under the deleted one, and the day does not call it missing. Emptied, the day names the money like that of any line that is off | `test_a_deleted_field_stands_in_for_a_line_that_is_off_too` |
| F19c8 | The day is locked, and an invoice comes later | Nothing on it moves, nor the Retail P&L; unlocked, the invoice stands under the deleted one | `test_a_locked_day_with_a_deleted_field_and_a_later_invoice` |
| F19c9 | A deleted one of the other side, or one only shown (not in the total) where the built-in one counts | Other money: the built-in line is filled as on any day | `test_a_deleted_field_of_the_other_side_holds_other_money`, `test_a_deleted_field_that_is_only_shown_holds_other_money` |
| F19c11 | One switched off before 2026-12-30 that a department or a payment type is still on, and the built-in line of its name is on | No deleted one: two lines, each with its own figure of the register, whatever is typed on either. An invoice goes on the built-in one, and the day is the same whichever paper came first | `test_one_the_register_still_fills_is_a_line_of_its_own`, `test_one_the_register_still_fills_and_an_invoice_are_two` |
| F19c15 | It was deleted while the feed was off, and the feed comes on | Its money is there once, on the page and on the Retail P&L, open or locked, also when the register's day arrives by itself | `test_a_deleted_field_stands_in_with_the_feed_off_and_on`, `test_the_feed_on_again_counts_a_deleted_fields_money_once`, `test_a_random_book_has_its_money_once` |
| F19c17 | A Cash Purchases of the store's own was not on the Retail P&L (its tick off), is deleted, and a vendor's cash invoice is that money | The statement has what it had: a delete moves no figure. The money taken off it, the built-in line has the invoice, and the statement too | `test_a_deleted_field_that_was_not_on_the_retail_pl` |
| F19c16 | The register had filled the built-in one, before the money was typed on the deleted one instead, and the day is locked | The day does not say that it has figures to take | `test_a_locked_day_with_a_deleted_field_has_nothing_to_take` |
| F19c12 | A year of such days, on the Retail P&L | They are read in a few questions, not one for each day | `test_many_days_on_a_deleted_field_are_read_at_once` |
| F19c10 | Two of one name that were on together since before 2026-12-29, and the store's own is deleted | One line from then on, by the rows above: what comes later for a day with money on the deleted one alone is that same money. A cash invoice that came after such a day was locked was counted beside it until then, and is not any more | `test_two_on_together_from_before_are_one_line_once_one_is_deleted` |
| F19c2 | A payment type's own line is deleted while its number is on it, and once the number is elsewhere; then the number is said to be a line of its own again | Refused, naming the payment type; then deleted; then the same line comes back, with its days | `test_a_payment_type_brings_its_deleted_line_back` |
| F19d | A payment type of its own kind, or a department put on In or Out, is called like a built-in line shown there ("Purchases") | Its line gets another name ("Purchases Payments", "Purchases 2"); a deleted one of that name stays deleted | `test_a_line_the_register_makes_takes_another_name`, `test_a_deleted_one_does_not_come_back_beside_a_built_in_one` |
| F20 | A field with money on old days is deleted (also minus money, or two days that add up to 0) | Those days keep it and its money, also when another box is typed there; the totals, the month and the Retail P&L do not move; a new day, both cards, the lists and the pickers do not show it | `test_a_deleted_field_keeps_the_days_that_have_money`, `test_deleting_a_field_moves_no_figure`, `test_a_deleted_field_is_offered_nowhere`, `StoreBookLines: says the past days keep it when a field with money is deleted` |
| F20b | The last money on a deleted field is taken off its old day | The day shows it no more | `test_a_deleted_field_leaves_a_day_with_its_money` |
| F20c | A field is deleted that a locked day has money on | The day stays as it is, locked and unlocked | `test_a_locked_day_keeps_a_deleted_field` |
| F21 | A built-in field the register fills is switched off | It asks first and names the departments | `StoreBookLines: asks before a built-in field the register fills goes off, naming its departments` |
| F21b | A field of the store's own that a department (its sales, discounts or refunds) or a payment type is on is deleted | Refused, naming them and where they are changed: the register would go on filling it. Once they are elsewhere it goes. The same for one put there while the delete waited its turn | `test_a_field_the_register_fills_is_not_deleted`, `test_a_department_put_on_a_field_while_its_delete_waits`, `StoreBookLines: a field the register fills says what is on it and is not deleted` |
| F21b2 | The same where the register's day close is not on: the tabs of the Chart of accounts that would move them are not there | Refused as well, naming all that is on it and that DineroBook support switches the day close on: no figure moves with a delete. On, it is freed and goes | `test_with_the_register_switched_off_a_filled_field_is_not_deleted`, `test_all_that_is_on_a_field_is_named_with_the_register_off`, `StoreBookLines: the server's no to a delete is said in Spanish too: %s` |
| F21b3 | A department switched off long ago still holds its register number and fills the field | Refused, naming it: it is on no list, so the sentence says to set up its number first; that done, the field goes | `test_a_field_an_old_department_still_fills_is_not_deleted` |
| F21b4 | One switched off that long ago whose number another department has now: the field goes, and a department of the old name is added | It waits for In or Out like a new one. The deleted field stays deleted, and its money is on the day once | `test_an_old_department_added_again_does_not_bring_a_deleted_field_back` |
| F21c | A field of the store's own is switched off (a page open since before 2026-12-30) | Refused, it says Delete: the switch is only for the built-in ones | `test_a_field_of_the_stores_own_has_no_switch`, `StoreBookLines: only the built-in ones have a switch` |
| F21d | A field switched off before that day: nobody on it, or a department or payment type still on it | The first reads as deleted. The second is a field like any other, on its card, with the feed off too; changed, it is on every day again | `test_one_switched_off_before_reads_as_deleted`, `test_one_switched_off_before_that_is_still_filled_is_listed` |
| F21e | A department or its discounts are put on a deleted field (a page open since before) | It is a field in use again, on its card and on every day | `test_a_department_put_on_a_deleted_field_brings_it_back` |
| F21e2 | The same, and a built-in line of its name is on by now | Refused ("Refresh the page"), nothing of that save is kept: beside the built-in one its money would be on the day twice | `test_an_old_page_does_not_bring_a_field_back_beside_the_built_in_one` |
| F21e3 | One switched off before 2026-12-30 with something still on it, also beside a built-in line of its name | No deleted field: its department is saved, gives it its new name, and an old one that is on it too comes back to it | `test_one_switched_off_before_with_something_on_it_goes_on_as_it_was` |
| F21f | A field made for a department type is deleted, and a new department of that type comes | It waits for In, Out or Don't show like any new one; the deleted field stays deleted | `test_a_new_department_does_not_land_on_a_deleted_field` |
| F21g | A department's own field was deleted, and In is said for the department again | The same field comes back with its days, and the log says so | `test_in_brings_a_departments_own_field_back_and_logs_it` |
| F21h | A department that was on a deleted field of its name gets another name | The deleted field keeps its name: by it, it is the built-in line (F19c1). One not deleted takes the new name with it | `test_a_renamed_department_does_not_rename_a_deleted_field` |
| F21i | A department follows its type again, and the line of its type was deleted (only the API says so, no page) | That line is in use again, like any other a department is put on | `test_a_department_back_on_its_types_deleted_line_brings_it_back` |
| F22 | A field is renamed | Every day and the Retail P&L show the new name, the money stays | `test_a_new_name_is_on_every_day_and_keeps_the_money` |
| F23 | A field with nothing on it, or only 0.00 on its days, is deleted | It goes whole, no row stays | `test_an_empty_field_leaves_nothing_behind` |
| F23b | Somebody types money on it at the moment it is deleted | It is deleted, and that day keeps it and the money; a day with only 0.00 does not show it | `test_money_typed_at_the_moment_of_the_delete_is_kept` |
| F23c | A payment type leaves its own line at that same moment | Its save goes through; the line with the money stays | `test_money_typed_as_a_payment_type_leaves_its_line` |
| F24 | Delete without its box | No Delete button, refused by the server; the page's words say nothing of it | `StoreBookLines: deletes only with the Delete box`, `test_who_may_do_what_with_custom_fields` |
| F24b | A field another line's formula names is deleted (no page makes a formula any more) | Refused, naming it; one only a deleted line names goes, and stays behind for it | `test_a_field_in_a_formula_is_not_deleted` |
| F24c | A deleted carried field is added again, and the one it carried is worked out since | Refused: only a typed figure is carried | `test_a_carried_field_does_not_come_back_to_one_that_is_worked_out` |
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
| F34 | A field is added, changed, deleted, brought back | Each is in the store's log by name | `test_adding_changing_and_deleting_a_field_is_in_the_log` |
| F35 | The store is purged | Its fields and their money go, another store's stay | `test_a_purged_store_leaves_no_field` |

## A department switched off long ago

Until 2026-12-10 a department was switched off, not deleted, and kept
its register number. The owner, 2026-12-30: no "Inactive" anywhere, it
is a deleted one.

| # | What happens | What is right | Test |
|---|---|---|---|
| D1 | The Chart of accounts, Departments | Not listed, no "Inactive" mark | `test_every_department_is_listed_and_no_deleted_one` |
| D2 | Transactions, Items, the Department filter | Its number reads as not set up, and is offered only when something was rung under it | `test_a_department_switched_off_long_ago_is_not_in_the_filter` |
| D3 | The register still sells under its number | The bell and the Departments page ask for the number; set up again, it is settled | `test_one_switched_off_long_ago_holds_no_number` |
| D4 | Nobody has answered yet | The days fill as before: its sales stay on the line they were on | `test_a_department_switched_off_long_ago_stops_no_day` |
