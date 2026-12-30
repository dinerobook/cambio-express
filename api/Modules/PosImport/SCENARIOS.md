# A day close report sent more than once: every case

The register writes one file per day close report (fuel, items,
departments, summary, tax, tank) and sends the same close again later,
each time under a new file name. The name holds the moment the register
wrote the file: three letters, three figures (340 in every real file
seen), then `YYMMDDHHMMSS`, then a number that grows with every file.

**The rule (owner, 2026-12-28): the copy the register sent last is the
one that counts, whichever arrives last.** Decided in `sent_later`
(`Services/movement_ingest.py`). Tests: `test_day_close_copies.py` (C)
and `test_movement_ingest.py` (M) in `tests/Modules/PosImport/`.

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | The same file name comes again | Nothing changes | M `test_resending_a_report_replaces_it` |
| 2 | A copy sent later arrives later | Its figures take the place of the first copy's, never added to them | C `test_the_copy_sent_later_takes_the_place` |
| 3 | An older copy arrives after a newer one (the store's internet was down) | The file is kept; the figures stay | C `test_an_older_copy_arriving_late_changes_nothing` |
| 4 | Four copies arrive in any order | Always the figures of the last one sent. Files uploaded at the same moment are stored one after another (`wait_for_staging`, Postgres only), so they are this case too | C `test_any_order_ends_at_the_copy_sent_last` |
| 5 | Two copies carry the same second | The higher number was sent later | C `test_the_number_decides_within_one_second` |
| 6 | The register is replaced and its number starts over | The time decides, not the number | C `test_a_number_that_starts_over_is_not_older` |
| 7 | The newer file was deleted under Developer → Files and the older one is still on the register | The newer figures stay | C `test_deleting_the_newer_file_does_not_let_the_older_in` |
| 8 | A cut off file comes again complete, after a newer copy | Kept and marked read; the newer figures stay | C `test_a_cut_off_file_sent_again_whole_is_still_the_older` |
| 9 | The newer copy cannot be read, the older one can | The older one's figures count | C `test_an_unreadable_newer_copy_stops_nothing` |
| 10 | An older copy was written before the period ended (another end time) | The figures and the dates of a booked day stay | C `test_an_older_copy_with_another_end_dates_nothing` |
| 11 | The first copy of one report to arrive is an old one with another end time; the newer one comes after it | The booked day is dated again once no report states the old end any more | C `test_a_newer_copy_with_another_end_dates_the_day_again` |
| 12 | The tank report, of which nothing is kept | It dates nothing; the next report does | C `test_the_tank_report_dates_nothing` |
| 13 | The newer copy of the only report that dates the day has no line | The booked day keeps its date | C `test_a_newer_copy_without_a_line_dates_nothing` |
| 14 | A Shift Close, or a second Store Close the same day | Another report: each keeps its own figures, whatever its time | C `test_another_report_is_never_an_older_copy` |
| 15 | Two stores send files with the same names | Each store has its own | C `test_each_store_has_its_own_copies` |
| 16 | A name that does not hold a time (a person renamed the file) | As before: the copy that arrived last | C `test_a_name_without_a_time_counts_as_it_arrives` |
| 17 | The Daily book took the newer copy's figures into its boxes, then the older one arrives | The boxes stay | C `test_the_daily_book_stays_at_the_newer_copy` |
| 18 | Someone typed a figure in the Daily book | Their figure stays, whichever copy arrives | the same test, with a typed figure |

Known, and left as it is:

- **The register's clock ran ahead and was put right.** The copy it
  sent with the time still to come counts as the last one until a copy
  with a later time comes. After an hour that is the next night; after
  a clock a year ahead it is never, since a close is sent again for a
  few nights only. The copies were the same all but once in the real
  files, so the figures are too.
- **An older copy that comes first and falls on another date of the
  books** (the same start, another end, more than half of it on another
  day). Its figures stay in the boxes of that date in the Daily book:
  the newer copy fills its own date only. No real close came with two
  ends.
- **A newer copy without a single line.** It leaves nothing to compare
  with, so an older copy that has lines is taken. None of the real
  reports was empty (the tank report always is, and nothing of it is
  kept).

# A transaction that comes in: every case

**The rule (owner, 2026-12-28): Retail → Transactions has nothing to do
with the day close or with booking.** A transaction is listed the moment
its file comes in, under its own date and time (its end, else its start).
The books (day closes, Item movement, stock, Daily book) read a day only
once it is booked, as before. Written by `Services/arrivals.py`; the
date is `own_time` in `Services/transactions.py`. Tests: `test_arrivals.py`,
`test_arrivals_random.py`, `test_reporting_date.py` and
`test_arrivals_migration.py` in `tests/Modules/PosImport/`, and the page's
own in `frontend/src`.

| What happens | What is right | Test |
|---|---|---|
| A sale on a day still open | Listed at once with its items and payments, on the Items tab too. Closes, Item movement and Daily book do not change, the day is not "booked" | `test_an_open_day_is_listed_and_the_books_do_not_move` |
| The day has a department number nobody set up | Listed all the same. Once the number is set up the day books: nothing twice, the same ids | `test_a_day_with_a_number_not_set_up_is_listed` |
| Someone closed the day by hand | Listed. The day stays theirs, never booked beside what they typed | `test_a_day_closed_by_hand_is_listed` |
| Somebody ties the page to booking again | This test fails | `test_the_page_never_asks_whether_a_day_is_booked` |
| The next day's first sale comes | The day is booked, every transaction once, and a link to one still opens it | `test_the_next_days_first_sale_books_the_day_once` |
| A refund, a void, a no sale, training mode | Each listed; the total adds sales and refunds only | `test_every_kind_is_listed` |
| A fuel prepay: deposit and completion in any order, a void one, chains of three (also over the day close), a cancelled one (its file first too), on the next register day | Always what booking the day writes: one of them counted | `test_a_prepay_is_listed_as_booking_writes_it_in_any_order` |
| One of two equal deposits is cancelled and its day booked, then the other's file comes | The other counts | `test_a_cancelled_prepay_replaces_one_deposit_only` |
| Both halves in one combined file | Counted once | `test_a_prepay_in_one_combined_file` |
| The completion of a deposit whose day is booked | The day is booked again without the deposit, the completion is listed | `test_a_completion_of_a_booked_days_deposit` |
| The same file again, the same transaction in another file or in a combined one | Listed once | `test_the_same_transaction_again_is_listed_once` |
| A cut off file, then the whole one | Its transactions, each once | `test_a_cut_off_file_sent_again_whole` |
| A copy with more readable transactions than the first | Its transactions take the place of the listed ones | `test_a_copy_with_more_transactions_replaces_the_listed_ones` |
| A sale of a day already booked | Listed at once; in the books when the day is booked again, once | `test_a_late_sale_is_listed_at_once_and_counted_once` |
| A new computer sends old days too, all listed at once | Each is booked all the same, one per upload | `test_days_older_than_the_auto_book_window_are_booked_one_per_upload` |
| A day waits for its department number; the next day is booked and its drawer count typed | The count stays with its day when the first one is booked | `test_the_drawer_count_stays_with_its_day` |
| One file cannot be listed | The others are; the file is kept and the day books with it | `test_one_file_that_cannot_be_listed_stops_nothing` |
| A combined file fails halfway | None of it stays; it is tried again within minutes | `test_a_file_that_fails_halfway_leaves_no_half_behind` |
| Booking fails, and the program sends the file again | Listed by the first try, not twice by the second | `test_a_booking_that_fails_lists_the_upload_all_the_same` |
| One of the server's processes could not list a file, the others do not know | Found by an upload some minutes later | `test_what_another_server_process_could_not_list_is_found_in_minutes` |
| A better copy of a file whose day is booked | The booked ones stay; with the day booked again all of them, each once | `test_a_better_copy_for_a_booked_day_leaves_what_was_booked` |
| Many big combined files were left behind | So many an upload, the rest by the next ones | `test_big_files_are_caught_up_a_few_at_a_time` |
| The whole listing step fails | The file is kept, the booking stands, the next upload lists both | `test_a_listing_that_fails_whole_is_made_up_by_the_next_upload` |
| Files that came before this release | The next uploads list them, 100 files or 600 transactions at a time, the newest first, 31 days back | `test_what_came_before_this_release_is_listed_by_the_next_upload` |
| Two stores with the same numbers and file names | Each its own | `test_two_stores_keep_their_own` |
| Two register days on one date, one booked and one open | The books of that date hold the booked one only | `test_a_neighbour_day_never_counts_an_open_days_sales` |
| Stock counted this morning, a sale this afternoon | The shelf moves when the day is booked, as before | `test_the_stock_reads_booked_sales_only` |
| Random stores, every kind of file late, twice and out of order | After every upload the books are what they are without the listing | `test_the_books_are_the_same_with_the_listing` |
| A sale after tonight's close | On the page tonight, in tomorrow's Daily book; the Items tab and both searches the same | `test_a_sale_after_the_close_is_under_its_own_date` |
| The Dashboard's register tile after tonight's close | Stays on today until tomorrow | `test_the_dashboard_stays_on_today_after_tonights_close` |
| A register day over two dates | Each sale under its own date; one date in the books | `test_a_register_day_over_two_dates_is_split_by_each_sale` |
| The same, the day seen on every page | The books on the majority date, Transactions by each sale | `test_store_b_day_shows_on_its_majority_date_everywhere` |
| Nobody closed the register for three dates | Each sale under its own | `test_a_day_nobody_closed_for_three_dates` |
| It began before midnight and ended after; it has no end; it has no time at all | The date it ended; the date it began; the date the books have | `test_the_end_says_it_then_the_start_then_the_books` |
| 12:00:00 AM and 11:59:59 PM | In the range of their date, and in no other | `test_a_range_takes_its_first_and_its_last_minute` |
| A store with no timezone, or any | The register's own clock decides | `test_the_date_is_the_registers_own_in_any_timezone` |
| The day's close report comes after the next day's first sales | The date of the books moves, the page does not | `test_a_late_close_report_moves_the_books_and_never_the_page` |
| The release goes live, twice, and back | Rows of before count as booked; going back takes the unbooked ones off | `test_up_twice_and_down` |
| The page is open while a sale comes in | It appears by itself within 30 seconds; a range in the past does not ask again | `posimport: asks again while the range reaches today` |
| One refresh fails (a deploy, the internet) | The list stays on the screen | `Transactions: keeps the list when one refresh by itself fails` |
| A sale comes in while the CSV is being made | The file is read again: no row twice, none lost | `csv: reads a list that grew meanwhile again` |

Known, and left as it is:

- **A late completion of a deposit that is booked on the same register
  day** (its file came after the next day's first sale). Both count in
  the total of the page until the day is booked again: the store's next
  upload, ten seconds later at the earliest, or once the department
  number it waits for is set up.
- **A day with nothing but a deposit that was completed on the next
  register day** has nothing to book. Its deposit stays listed, marked as
  replaced.
- **A file that could not be listed on its own** is tried again by an
  upload five minutes later, and written when its day is booked.
- **The Dashboard's register tile and Item movement count by the
  register day**, and their links open Transactions, which lists by each
  sale's own date: after a close before midnight the two can differ by
  the sales rung since. Whether the tile should count by the sale's own
  date is the owner's to say.

# The register's own clock: every case

**The rule (owner, 2026-12-29): a register time shows as the register
wrote it.** The register's files carry the store's wall clock and no
timezone, so the time leaves the server as written (`register_clock` in
`Services/transactions.py`) and every page reads it with `REGISTER_CLOCK`
(`frontend/src/lib/datetime.ts`). Until then it was turned into UTC with
the store's timezone and back on the page: a store with none saved had
every register time five or six hours early. Tests: `test_register_clock.py`
and `test_register_prices.py` in `tests/Modules/PosImport/`, the
page tests in `frontend/src`.

| What happens | What is right | Test |
|---|---|---|
| The store has no timezone, the register closed at 11:02 PM | 11:02 PM, on the Daily book, Transactions, its Items tab, the receipt, the transaction's page and the Dashboard | `test_every_page_gets_the_registers_own_time`, `test_the_day_closes_period`, `RegisterClock: shows what the register wrote on every page` |
| Any timezone is saved, the right one or a wrong one | The same 11:02 PM | `test_the_day_closes_period`, `StoreBookDay.register: shows the period on the register's own clock` |
| Someone looks from a computer in another country | The same 11:02 PM | `RegisterClock: shows what the register wrote on every page` |
| The timezone is changed later | No register time moves | `test_every_page_gets_the_registers_own_time` |
| The night the clocks change: 1:30 AM twice, 2:30 AM that does not exist | As written | `test_the_nights_the_clocks_change` |
| A sale at 11:59 PM | Shown on the date the From / To range lists it under | `test_the_date_shown_is_the_date_it_is_listed_under` |
| The CSV | The same time as the list | `RegisterClock: writes the register's own time in the CSV` |
| The time the register's file arrived | A real moment: UTC, like every other timestamp, never the register's clock | `test_the_day_closes_period` |
| The register gave no time | "—", or the date alone, as before | `test_no_time_stays_no_time` |
| A sale comes after a person typed another price, in a store with no timezone | The later one counts: the sale's time is read in the state's timezone there, or US Central, like a cost's date, not as UTC | `test_a_store_with_no_timezone_takes_the_later_price` |
| The item's Price history, where a sale brought the price | The sale's own time; what a person changed is a moment, on the store's clock | `test_the_price_history_has_the_registers_own_time`, `ItemPage: lists its price history` |
| A new page shows a register time as a real moment | A test fails | `sourceGuards: shows a register time on the register's own clock` |

Known, and left as it is: the Price history keeps a register's price as a
moment, to put it in order with what people typed. A store that saves its
first timezone later, and another one than its state's, sees the rows of
before move by the difference.

# A new store's timezone: every case

**The rule (owner, 2026-12-29): a new store takes its timezone from its
state** (`timezone_for_state` in `api/Core/Address.py`). It is a first
answer: Store settings → General changes it. Tests:
`tests/Modules/Auth/test_state_timezone.py`.

| What happens | What is right | Test |
|---|---|---|
| Someone signs up with a state | The state's timezone | `test_sign_up_takes_the_timezone_of_the_state` |
| Someone signs up without one | None saved, as before: Store settings asks for it, register times show right all the same | `test_sign_up_without_a_state_saves_none` |
| The superadmin adds a store with its address | The store's state, not its Admin's | `test_the_superadmins_new_store` |
| The store's address is left empty, the Admin's is not | The Admin's state | `test_the_superadmins_new_store` |
| A state in two timezones (Texas, Florida, Tennessee...) | The one most of it is in | `test_every_state_has_its_timezone` |
| Puerto Rico, Guam and the other territories | None: not on the list Store settings offers | `test_every_state_has_its_timezone` |
| The list here and the page's "Detect from address" | The same answer for every state | `test_the_page_and_the_server_say_the_same` |

A store that exists already changes nothing by itself: its timezone is
on Store settings → General, with "Detect from address".

Known, and left as it is: a state with two timezones gets the one most of
it is in, so a shop in El Paso, Knoxville or Pensacola is one hour off
until somebody changes it on Store settings. Sign-up asks one address,
the person's: a shop in another state than theirs is changed there too.
