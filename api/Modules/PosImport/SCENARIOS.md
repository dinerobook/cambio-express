# A day close report sent more than once: every case

The register writes one file per day close report (fuel, items,
departments, summary, tax, tank) and sends the same close again later,
each time under a new file name. The name holds the moment the register
wrote the file: three letters, three figures for the format, then
`YYMMDDHHMMSS`, then a number that grows with every file.

**The rule (owner, 2026-12-28): the copy the register sent last is the
one that counts, whichever arrives last.** Decided in `sent_later`
(`Services/movement_ingest.py`). Tests: `test_day_close_copies.py` (C)
and `test_movement_ingest.py` (M) in `tests/Modules/PosImport/`.

| # | What happens | What is right | Test |
|---|---|---|---|
| 1 | The same file name comes again | Nothing changes | M `test_resending_a_report_replaces_it` |
| 2 | A copy sent later arrives later | Its figures take the place of the first copy's, never added to them | C `test_the_copy_sent_later_takes_the_place` |
| 3 | An older copy arrives after a newer one (the store's internet was down) | The file is kept; the figures stay | C `test_an_older_copy_arriving_late_changes_nothing` |
| 4 | Four copies arrive in any order, all at once | Always the figures of the last one sent | C `test_any_order_ends_at_the_copy_sent_last` |
| 5 | Two copies carry the same second | The higher number was sent later | C `test_the_number_decides_within_one_second` |
| 6 | The register is replaced and its number starts over | The time decides, not the number | C `test_a_number_that_starts_over_is_not_older` |
| 7 | The newer file was deleted under Developer → Files and the older one is still on the register | The newer figures stay | C `test_deleting_the_newer_file_does_not_let_the_older_in` |
| 8 | A cut off file comes again complete, after a newer copy | Kept and marked read; the newer figures stay | C `test_a_cut_off_file_sent_again_whole_is_still_the_older` |
| 9 | The newer copy cannot be read, the older one can | The older one's figures count | C `test_an_unreadable_newer_copy_stops_nothing` |
| 10 | An older copy was written before the period ended (another end time) | The figures and the dates of a booked day stay | C `test_an_older_copy_with_another_end_dates_nothing` |
| 11 | A Shift Close, or a second Store Close the same day | Another report: each keeps its own figures, whatever its time | C `test_another_report_is_never_an_older_copy` |
| 12 | Two stores send files with the same names | Each store has its own | C `test_each_store_has_its_own_copies` |
| 13 | A name that does not hold a time (a person renamed the file) | As before: the copy that arrived last | C `test_a_name_without_a_time_counts_as_it_arrives` |
| 14 | The Daily book took the newer copy's figures into its boxes, then the older one arrives | The boxes stay | C `test_the_daily_book_stays_at_the_newer_copy` |
| 15 | Someone typed a figure in the Daily book | Their figure stays, whichever copy arrives | `tests/Modules/StoreBook/test_empty_box_register.py` |

Known, and left as it is:

- **The register's clock was set back.** A copy sent after that may carry
  an earlier time and is taken for the older one, until a copy with a
  later time comes.
- **A newer copy without a single line.** It leaves nothing to compare
  with, so an older copy that has lines is taken. None of the real
  reports was empty (the tank report always is, and nothing of it is
  kept).
