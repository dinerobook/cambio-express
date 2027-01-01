# Departments: every scenario, and the test that holds it

> `tests/Modules/DayClose/test_scenarios_table.py` fails when a test named
> here is gone. **Changing the default departments, a department's number
> or how a name is written: find your rows first.** A case that is not here
> is written here, with what is right, before its code.

**How a new case is found.** Every two of these are put together once:

1. **Who**: the store's Admin, a person with one of the boxes (Departments
   Add, Departments Edit, Chart of accounts), a person with none, another
   store, two people at once.
2. **The store**: new and empty, no timezone, no register, the register
   feed off, months behind it, forty departments of its own.
3. **The register's file**: none yet, one name that fits, two that fit,
   none that fits, a minus, a plus, a number another department has.
4. **What is there already**: the same name, the same number, the same
   kind under another name, a deleted one, a Daily book field of the name.
5. **What the person does**: as offered, unticks, another number, a wrong
   number, presses twice, presses again next year.

Written `File: title`, a test is a page test (`File.test.tsx`).

## The button "Import default departments"
| What happens | What is right | Test |
|---|---|---|
| A new store, no timezone, no register file: the button, then Add | All 13 are made, each with its type, its tax and what the store keeps; nothing waits for an answer | `test_a_new_store_gets_all_thirteen` |
| Nobody presses it | No store has a department | `test_nothing_is_made_until_somebody_presses` |
| The name of each default is read the way any name is | It says the type it has, so its form opens without a doubt | `test_every_default_reads_as_what_it_is` |
| One is unticked | That one is not made | `test_an_unticked_one_is_not_made`, `DefaultDepartmentsModal: an unticked one is not sent` |
| Nothing is ticked | The button is off; an empty list is refused | `test_an_empty_list_is_refused`, `DefaultDepartmentsModal: nothing ticked, nothing to add` |
| A default that does not exist, or one twice | Refused, nothing is saved | `test_an_unknown_or_double_one_is_refused` |
| Two people press it, or a page open since before | The second is told the list changed and sees it as it is now; nothing is made twice | `test_the_second_press_makes_nothing_twice`, `test_two_presses_at_the_same_moment_make_one`, `DefaultDepartmentsModal: a list that changed is read again` |
| A person without Departments Add | No button; the route refuses | `test_it_needs_departments_add`, `DepartmentsManager: without Add there is no import and no default departments` |
| Another store | Only the person's own store gets them | `test_only_the_persons_own_store_gets_them` |
| The log | Says who made which, with their numbers | `test_the_log_names_what_was_made` |
| A store with no department | The empty list has the button too, beside Add and Import | `DepartmentsManager: an empty list offers the default departments` |
| Saving fails | The popup stays with what was typed and says why | `DefaultDepartmentsModal: a refusal stays in the popup` |
| Enter in a number box | Goes on to the next box and makes nothing: only the button does | `DefaultDepartmentsModal: Enter goes on to the next box and makes nothing` |
| The popup opens by the keyboard | It starts on the first tick, never on the X | `DefaultDepartmentsModal: starts on the first tick` |
| The list does not load | It says so, with Retry | `DefaultDepartmentsModal: a list that does not load can be asked again` |

## Its register number
| What happens | What is right | Test |
|---|---|---|
| Fuel | Comes with 1024, the same in every store | `test_only_fuel_comes_with_a_number` |
| Another number of the register is called fuel too | Fuel stays 1024, and that name is not shown beside it | `test_a_second_fuel_number_is_not_said_to_be_1024` |
| No register file yet | The other boxes are empty, never a number we made up | `test_only_fuel_comes_with_a_number` |
| The register sold under a number whose own name fits one | That number is in its box, the register's name beside it | `test_the_registers_own_name_fills_the_number` |
| Two numbers fit one default | The one called just like it; else the box is empty | `test_two_that_fit_are_not_guessed` |
| The register says "CHECK CASH" with minus amounts | It is the check: Check Cash, Out | `test_check_cash_goes_by_the_sign` |
| The register says "CHECK CASH" with plus amounts | It is the fee: Check Cash Fee, In | `test_check_cash_goes_by_the_sign` |
| "CHECK CASH" that came to nothing on its last day | Neither: the person says | `test_check_cash_goes_by_the_sign` |
| A payout whose name does not say so ("MONEY TRANS PAID OUT", "LOTTERY" with a minus) | No box of money that comes in takes its number: the person says | `test_a_payout_is_no_number_of_money_in` |
| "TAXABLE" and "NON TAXABLE" | Theirs by the name only: beer is taxable too and fits none | `test_goods_fit_by_the_name_only` |
| A number another department has is typed | Said under its box; nothing is saved | `test_a_number_somebody_has_saves_nothing`, `DefaultDepartmentsModal: a number in use is said under its box` |
| One number in two boxes | Said under the second before anything is sent | `DefaultDepartmentsModal: one number in two boxes is said before saving` |
| A number with a dash or a blank in it | Said under its box | `DefaultDepartmentsModal: a number that is none is said` |
| Two wrong numbers, one is put right | The other stays marked | `DefaultDepartmentsModal: the other wrong number stays marked` |
| Two numbers with a comma | Both are its | `test_one_may_have_several_numbers` |
| Days that waited for these numbers | Take the register's figures at once | `test_the_days_that_waited_fill_themselves` |

## One the store has already
| What happens | What is right | Test |
|---|---|---|
| A department of that name, whatever its capitals and dashes | "You have it already", no tick | `test_one_of_the_name_is_there_already`, `DefaultDepartmentsModal: one that is there has no tick` |
| 1024 is on "Gas" | Fuel is there already, as Gas | `test_the_one_with_its_number_is_there_already` |
| The same thing under another name ("Scratch Off") | Lottery Sales is there already, as Scratch Off: two would split its money | `test_the_same_kind_under_another_name_is_there_already` |
| Another payout ("Money Transfer Paid Out") | Is no Check Cash: that one is offered, and its number does not ask for the payout | `test_another_payout_is_not_the_check` |
| The check under another name ("Checks", a payout) | Check Cash is there already, as Checks | `test_a_check_by_another_name_is_the_check` |
| "Diesel Exhaust Fluid" has the type Fuel | Is not the pumps: Fuel is offered with 1024 | `test_a_fuel_off_the_shelf_is_not_the_pumps` |
| "Check Cash" is the store's fee | Both are there: the fee is it, and the name is taken | `test_a_fee_called_check_cash_is_both` |
| Beer, cigarettes | Are no Taxable Items: that one is offered | `test_goods_of_another_name_do_not_stand_for_it` |
| Check Cash and Check Cash Fee | Two rules of the register: the check is money out, its fee is income | `test_the_check_and_its_fee_are_the_registers_two_kinds` |
| A default the store deleted | Offered without a tick, it says so; ticked, the same department comes back with its old days | `test_a_deleted_one_starts_unticked_and_comes_back`, `DefaultDepartmentsModal: a deleted one starts without a tick` |
| The deleted one was called nearly that ("Non Taxable") | The same: without a tick, and it says so | `test_a_deleted_one_of_nearly_its_name_is_said` |
| All of them are there | It says so; there is nothing to add | `DefaultDepartmentsModal: all there, nothing to add` |

## In or Out
| What happens | What is right | Test |
|---|---|---|
| The register feed is on | Each is on the Daily book at once, In or Out as its row says; fuel and goods show where the register has a place | `test_each_goes_in_or_out_as_its_row_says` |
| The person has no Chart of accounts box | They are made and wait for the one who has it; the popup shows no In / Out | `test_without_the_chart_box_they_wait`, `DefaultDepartmentsModal: says nothing of In and Out where the Daily book takes none` |
| The register feed is off | They are made; the Daily book gets no field | `test_without_the_feed_the_daily_book_is_left_alone` |
| The store has a field of its own of that name | The department goes on it, no "Lottery Sales 2" | `test_a_field_of_the_name_is_used` |
| A day close with every one of them | In less Out is what the register rang, counted by hand | `test_a_day_close_on_all_of_them_adds_up` |

## A number that comes later: "Set up"
| What happens | What is right | Test |
|---|---|---|
| Its name fits a department with no number | "Is this your Lotto Sales?" Yes puts the number on it; no second one is made | `test_a_later_number_names_the_department_it_fits`, `DepartmentsManager: a number that fits a department asks first` |
| The person says no | The form opens as before, filled in from the register | `DepartmentsManager: a number that fits a department asks first` |
| That department has a number already | Nothing is asked, the form opens | `test_one_with_a_number_is_not_offered` |
| A department of the register's very name has no number | It is offered, also when it is no default | `test_a_later_number_names_the_department_it_fits` |
| Two departments without a number could be it | Nothing is asked | `test_two_it_could_be_are_not_offered` |
| Somebody gave that department a number meanwhile | Both are its, none is taken away | `DepartmentsManager: a number that fits is added to what the department has by now` |
| The number cannot be put on it (somebody was first) | The question stays and says why | `DepartmentsManager: says in the popup why the number could not be saved` |
| A person without Departments Edit | The form opens: putting a number on a department is a change | `DepartmentsManager: without Edit the form opens at once` |

## Every word starts with a capital
| What happens | What is right | Test |
|---|---|---|
| "LOTTO PAID IN", "lotto paid in" | Lotto Paid In; ATM, EBT, POS stay (the rule is `api/Core/Names.py`) | `test_a_department_is_written_with_capitals` |
| Only the capitals are changed ("Otb" to "OTB") | They stay as typed, also at the next save | `test_only_the_capitals_changed_stay` |
| A department is renamed | Its field on the Daily book is written the same way | `test_the_field_follows_with_its_capitals` |
| A department made with a price book file | Written the same way | `test_a_price_book_file_makes_them_with_capitals` |
| The same file is imported again | "Up to date": capitals are no change | `test_the_same_file_again_changes_no_capitals` |
| The register's own name for a number not set up | Shown with capitals on the page and in the form | `test_the_registers_name_is_shown_with_capitals` |
| A field of the store's own: added, renamed, brought back | Written the same way | `test_an_own_field_is_written_with_capitals` |
| A way of paying, and the field it makes | Written the same way | `test_a_payment_type_is_written_with_capitals` |
| An expense name: added, renamed, from the starting list | Written the same way | `test_an_expense_name_is_written_with_capitals` |
| The superadmin's starting fields | Written the same way | `test_a_starting_field_is_written_with_capitals` |
| The built-in fields, on the server and on the screen | Written the same way | `test_the_built_in_fields_are_written_with_capitals`, `names: every name of the Daily book and a department starts with capitals` |
| Names saved before this | Changed once by the migration; no figure, line or number moves | `test_the_names_from_before_are_written_with_capitals` |
| The migration's own copy of the rule (it imports nothing of the app) | Writes every name as the app does | `test_the_migration_writes_names_as_the_app_does` |
| Two old names of one store that would become one | The second stays as it was | `test_a_name_that_is_taken_stays_as_it_was` |

## "Import"
| What happens | What is right | Test |
|---|---|---|
| The button and the popup for a Modisoft file, on Departments and on the Price book | Say "Import", no other program's name; the popup's one line still says which file it reads | `names: no button or title says another program's name` |
