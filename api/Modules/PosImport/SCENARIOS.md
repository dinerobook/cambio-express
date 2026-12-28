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
