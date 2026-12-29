# Employees: every person once, and the test that holds it

> `tests/Modules/Admin/test_people_scenarios_table.py` fails when a test
> named here is gone. **Changing Employees, a login or an invite: find
> your rows first.** The rules are in the header of
> `Services/employees.py` and in `api/Modules/Auth/INVARIANTS.md` ("One
> person, one line"). (Owner, 2026-12-28: "banda ek hi bar banega, admin
> bhi ek terha ka employee hi ha".)

A person at a store is one `StoreEmployee` row. Their login, their own or
one from another store, hangs on that row. "Nothing on it" below means:
payroll off, no pay details, no hours, shifts, passkey or transfers.

Written `File: title`, a test is a page test (`File.test.tsx`).

## A login is made
| What happens | What is right | Test |
|---|---|---|
| Somebody signs a store up | Its Admin is on Employees, payroll off | `test_a_new_stores_admin_is_on_employees` |
| The superadmin adds a store | The same | `test_the_superadmins_new_store_has_its_admin_on_employees` |
| A login is made at the store | One line, with that login | `test_a_login_made_at_the_store_is_one_line` |
| It is made with the email of a person already there | That person gets it | `test_a_login_with_a_persons_email_is_that_person` |
| The email is on somebody of another name | Refused, and it says who: a login is never put on another person | `test_a_login_is_never_put_on_somebody_else` |
| Somebody joins by an invite that named nobody | One new line, payroll off | `test_joining_by_an_invite_makes_one_line` |
| An invite is sent to the email of a person with no login | It is that person's invite | `test_an_invite_to_a_persons_email_is_that_persons` |
| To an email two people have | Nobody is guessed at: a line of its own | `test_an_invite_to_a_shared_email_is_nobodys_line` |
| A person of another store accepts | One line here; their own store and profile unchanged | `test_a_person_from_another_store_is_one_line_here_too` |
| They accept an invite made for a person already on the list | That line, not a second | `test_a_person_from_another_store_takes_the_line_the_invite_was_for` |

## Logins from before
| What happens | What is right | Test |
|---|---|---|
| A login without a line, at the next start | It gets one, payroll off | `test_start_gives_every_old_login_its_line` |
| It accepted an invite made for a line | That line, whatever the names say | `test_start_takes_an_accepted_invites_word_first` |
| A line with the same email and no login | Joined | `test_start_joins_the_same_email` |
| Two lines with that email (the shop's own) | Nobody is guessed at | `test_start_does_not_join_a_shared_email` |
| An email two logins or two lines have, with names that could be one person's | Says nothing: a line of their own | `test_start_joins_no_email_that_two_share` |
| Two old logins with one email | The email says nothing; the line is hers whose whole name it has, the other gets a line of their own | `test_start_gives_two_logins_of_one_email_a_line_each` |
| The same, and the Admin's is the older login | Still hers | `test_start_puts_the_right_one_of_a_family_on_the_line` |
| One line with it, of another name | One person only when every word of the shorter name is in the longer (an initial counts, no name too) | `test_start_reads_the_names_beside_one_email` |
| A line two logins could be on, or a login two lines could be for | Nobody is guessed at; the Admin joins them on the person's page | `test_start_leaves_a_line_two_logins_could_be_on` |
| Any join | The log says so, and keeps an email or a phone that is not shown any more | `test_start_writes_a_join_in_the_log` |
| The line is switched off | Joined, and still off | `test_start_leaves_a_switched_off_person_off` |
| The same full name, one line and one login | Joined, on the login's email, and the log says so | `test_start_joins_the_same_name_when_there_is_one_of_each` |
| The same name twice | Nobody is guessed at: each login gets its own line | `test_start_does_not_guess_between_two_of_a_name` |
| A line of its name that is another person's already | Theirs it stays | `test_start_takes_nobody_off_their_line` |
| Two logins of a name, one on its line already | Still not guessed at | `test_start_counts_every_login_of_a_name` |
| A deleted login, a platform login | No line | `test_start_leaves_deleted_and_platform_logins_out` |
| The start runs again | Nothing changes | `test_a_second_start_changes_nothing` |
| Two web workers start at once | The second finds it done | `test_the_other_worker_finds_the_logins_done` |
| A login the old release made during the minutes of a deploy | Its line comes at the next start; added by hand before that, it is joined by its email | `test_start_joins_the_same_email` |
| A person of another store the old release took off in those minutes | Their line lets go of them at the next start, as below | `test_start_lets_go_of_people_the_old_release_removed` |
| A person's line and login held two emails | The page shows the one they sign in with | `test_the_page_shows_the_email_they_sign_in_with` |

## Adding and changing
| What happens | What is right | Test |
|---|---|---|
| Add employee with the email of somebody here | Refused, and it says who | `test_adding_an_email_that_is_here_names_that_person` |
| The same, on the page | Their page opens | `Employees: opens the person when the email is already here` |
| By someone who may not change people | The box says who has it | `Employees: names the person when the viewer may not open them` |
| In other letters, or with blanks | Still that person | `test_adding_an_email_that_is_here_names_that_person` |
| The email of a person at a store of somebody else's | Added; nothing is said about it | `test_an_email_of_another_store_is_not_given_away` |
| No email | Added | `test_people_without_an_email_are_added` |
| A person's email changed to somebody else's | Refused, nothing written | `test_changing_an_email_to_somebody_elses_is_refused` |
| The same, on the page | The Email box says it, whatever tab was open | `EmployeeForm: says a refused email under the Email box, on its own tab` |
| Saved again as it was | Saved | `test_saving_a_person_again_changes_nothing_about_their_login` |
| An old login with a username only is saved | Saved; the username still signs them in | `test_an_old_username_login_can_be_saved` |
| It is given an email and a phone | The username, the email and the phone all sign them in, after picking the store too | `test_an_old_username_keeps_working_beside_an_email` |
| Another store is picked beside that email or phone | Refused: a login opens at its own store only | `test_an_email_signs_in_at_its_own_store_only` |
| A phone that signs a colleague in | Refused; their own again is saved | `test_a_phone_signs_in_one_person` |
| A colleague's phone is on their page from before | Saved with the rest; it does not sign them in | `test_a_colleagues_phone_from_before_does_not_stop_a_save` |
| Two people have shared a phone and a password from before | Neither is opened by it; their emails still sign them in | `test_two_who_share_a_phone_are_not_guessed_between` |
| Their own profile gets a colleague's email | Refused, under the box | `test_a_profile_takes_no_colleagues_email` |
| The email of a person from another store | Theirs: shown, never changed here | `test_the_email_of_a_person_from_another_store_is_theirs` |
| Their page | The email is closed, no password box, and a save does not send the email | `EmployeeForm: shows their email closed, asks no password, and does not send the email` |

## Two lines that are one person
| What happens | What is right | Test |
|---|---|---|
| A login is linked to a person | One line: the one the login had goes | `test_linking_a_login_leaves_one_line` |
| The login's own line has hours or pay on it | Refused: nothing with history is deleted | `test_linking_never_deletes_a_line_with_something_on_it` |
| The person already has a login | Refused | `test_a_person_with_a_login_takes_no_second` |
| The logins offered to join | Only those of a line with no payroll, from this store, that the viewer may change | `EmployeeForm: offers to join only the lines that have no pay of their own` |
| Unlinked | Two people: the login keeps a line of its own | `test_unlinking_makes_two_people_each_once` |
| The same, and a third person has that email | The login goes on nobody else's line | `test_unlinking_never_puts_the_login_on_a_third_person` |

## A login goes
| What happens | What is right | Test |
|---|---|---|
| Deleted, nothing on the line | The line goes too | `test_deleting_a_login_takes_its_empty_line` |
| Deleted, with something on it | The person stays, without a login | `test_deleting_a_login_keeps_a_person_with_hours` |
| A person from another store is removed here | Off the list, or kept switched off when they have hours | `test_removing_a_person_from_another_store` |
| They come back, or a login is made for somebody switched off | The same line, active again | `test_a_person_who_comes_back_is_active_again` |
| Their own store is cleaned up for good | The line here stays, without a login | `test_cleaning_up_their_own_store_leaves_the_line_here` |

## Who may
| What happens | What is right | Test |
|---|---|---|
| A cashier with Users Edit and a person above them | Refused whatever is changed, pay and Active too, from another store too | `test_a_person_above_you_is_not_yours_to_change` |
| The same, on that person's page | Shown, every box closed, no Save | `EmployeeForm: only shows a person above the viewer` |
| Another store's person | Not found | `test_another_stores_people_stay_theirs` |
| The only Admin comes from another store | No change of role, no remove | `Employees: offers no change of role or remove for the only Admin` |
| A person from another store, for whoever may change people | Change role and Remove, never Unlink or Deactivate | `Employees: changes the role of a person from another store, and takes them off` |
| The same, on their page | The same | `EmployeeForm: offers neither for the store's only Admin` |
| View only | The list, no buttons | `Employees: hides every action from a viewer with view rights only` |

## Payroll on and off
| What happens | What is right | Test |
|---|---|---|
| Everyone who was on the list before | On | `test_people_from_before_have_payroll_on` |
| Added by hand | On, as the form says; off when it is switched off | `test_payroll_is_what_the_form_said` |
| Made with a login | Off until it is switched on | `test_a_new_stores_admin_is_on_employees` |
| Switched off on the person's page | The other payroll boxes go | `EmployeeForm: shows the payroll boxes only while payroll is on` |
| Switched on again | They come back as they were | `test_switching_payroll_off_keeps_what_was_typed` |
| New entry on Payroll | Only people with payroll on | `AdminTimeClock: offers only people with payroll on for a new entry` |
| Payroll switched on, and New entry right after | The person is there: every list of people is read again | `employees: reads every list of the store's people again, and nothing else` |
| Nobody has payroll on | It says where to switch it on | `AdminTimeClock: says where to switch payroll on when nobody has it` |
| The list of people could not be read | It says that, not "nobody" | `AdminTimeClock: does not say nobody is on payroll while the list is missing` |
| An entry sent for a person with payroll off | Refused, and the name goes from the form | `test_no_new_entry_for_a_person_with_payroll_off`, `AdminTimeClock: reads the people again when an entry is refused` |
| Hours from before it was switched off | Still there, and can be corrected | `test_old_hours_stay_when_payroll_is_switched_off` |
| That entry opened on Payroll | It keeps its person | `AdminTimeClock: keeps an old entry's person when their payroll is off by now` |
| Payroll's own filter by person | Everybody, so old hours of somebody off payroll are still found | `AdminTimeClock: the filter by person still lists somebody whose payroll is off` |

## Payroll off, on the Time clock and the Schedule
| What happens | What is right | Test |
|---|---|---|
| The Time clock is opened | Only people with payroll on | `TimeClock: offers only people with payroll on` |
| Somebody is clocked in and their payroll is switched off | They stay in the list until they clock out, then go | `TimeClock: keeps a person who is clocked in until they clock out` |
| Their breaks and their clock out | Taken as ever, the hours count | `test_a_shift_that_is_open_can_be_finished_with_payroll_off` |
| Payroll switched off while a Time clock is open on another screen, then Clock in | Refused, it says where payroll is switched on, and the name goes | `test_no_clock_in_with_payroll_off`, `TimeClock: reads the people again when a punch is refused` |
| Payroll switched on again | They can clock in | `test_no_clock_in_with_payroll_off` |
| Payroll switched on in the office while a Time clock stands open on the counter | Their name comes by itself, within a minute | `TimeClock: shows a person by itself once their payroll is switched on` |
| The list of people cannot be read again, for a moment | The page stays as it is, so a clock out can be tried again | `TimeClock: keeps the form when the people cannot be read again` |
| Nobody has payroll on | It says where to switch it on | `TimeClock: says where to switch payroll on when nobody has it` |
| The same, for somebody who may not change people | No button that leads nowhere | `TimeClock: does not send somebody to Employees who cannot change a person` |
| Punch credentials | People with payroll on, and whoever still has a passkey or an open shift | `test_punch_credentials_list_who_punches` |
| Add shift on the Schedule | Only people with payroll on | `AdminTimeClockSchedule: offers only people with payroll on for a new shift` |
| A shift sent for a person with payroll off | Refused, and the name goes from the form | `test_no_new_shift_for_a_person_with_payroll_off`, `AdminTimeClockSchedule: reads the people again when a shift is refused` |
| A shift planned before it was switched off | Still on the week; its time can be changed and it can be deleted | `test_a_planned_shift_stays_when_payroll_is_switched_off` |
| That shift opened | It keeps its person | `AdminTimeClockSchedule: keeps the person of a planned shift whose payroll is off by now` |
| That shift given to somebody else with payroll off | Refused | `test_a_planned_shift_stays_when_payroll_is_switched_off` |
| Nobody has payroll on, shifts were planned | They are still shown, no Add shift, and it says where to switch it on | `AdminTimeClockSchedule: still shows the planned shifts when nobody is on payroll` |
| Nobody has payroll on, an empty week | It says where to switch it on | `AdminTimeClockSchedule: says where to switch payroll on when nobody has it` |
| The missed shifts email | Not about a person who cannot clock in: payroll off, or inactive | `test_no_missed_shift_for_a_person_with_payroll_off` |

## The lists
| What happens | What is right | Test |
|---|---|---|
| Employees | One list: no second one for logins, none for other stores | `Employees: has one list for everybody` |
| Rate and hire date of somebody not on payroll | "Not on payroll", never an old amount | `Employees: shows no pay for a person who is not on payroll` |
| A person waiting on an invite | Says so on their line, and is not listed again below | `Employees: shows a waiting invite on the person's own line` |
| An open invite of somebody who has a login by now | Listed below, so it can be cancelled | `Employees: an invite of somebody who has a login by now is listed below` |
| The superadmin's Users, a login whose name is its email | The email once | `SuperadminUsers: writes the email once` |
| A store's Users on the superadmin's store page | The email once | `SuperadminStoreDrill: writes the email once` |
