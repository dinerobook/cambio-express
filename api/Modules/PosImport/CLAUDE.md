# PosImport — the register's files (Retail)

> Loaded automatically when Claude reads a file in this folder. The
> Windows side is `desktop/windows/Processor/README.md`; what a day
> close does to the books is `api/Modules/StoreBook/CLAUDE.md`.

An upload is two steps, each its own commit, in
`Controllers/__init__.py`: **stage** (the file and its tickets are
stored, nothing is lost whatever comes next), then
`book_after_upload` (`Services/agent.py`), which holds the store's row
(`lock_store`) while it books, so two uploads at once cannot leave a
ticket behind.

- **BOInBox files are only kept** (owner, 2026-12-25): what a back
  office writes for the register (item changes, fuel prices, report
  requests) comes in on its own route, `POST
  /posimport/agent/upload-boinbox`, into its own table
  `retail_pos_boinbox_file` (`Services/boinbox.py`), and is shown on
  Developer → Files → BOInBox. Nothing reads it into the books, and it
  never takes the store's lock: its own route also has its own rate
  limit, so neither Passport folder can hold up the other. A password, PIN
  or security code in such a file is blanked before it is hashed or stored
  (`without_secrets`), and never reaches Sentry.
- **One store's register uploads are staged one after another**
  (`wait_for_staging`, a Postgres lock of its own, not the store's row):
  two uploads at once must not both miss the other's ticket.
- **Whether a day is booked is asked after the lock, never decided at
  staging**: another upload may be booking it that very moment. Staging
  only notes which days a file touches (`rebook_days`, `redate_day`,
  `days`).
- **A ticket that comes after its day was booked re-books that day**
  (`mark_late_day` at staging). One whose department number was not set
  up yet is booked when the number is added (`book_late_after_mapping`,
  called by DayClose).
- **A day books with what can be read.** A file that cannot be read is
  kept and shown on Developer → Files; it stops no day. Sent again, a
  copy with more readable tickets replaces it. One bad ticket in a combined file does not
  drop the others.
- Only the dates a day was or is shown on are rebuilt. The drawer count
  and its note stay on the date they were typed on.
- **Training mode is no sale** (`counts_toward_sales`, and its SQL twin
  in `Services/transactions.py`): the ticket is listed, no total counts
  it. Change both together.
- Deleting old files (Developer → Files) leaves out what still holds
  tickets of a day not booked, or of an open day.
- An event's date and time are EventStartDate / EventStartTime (or
  EventEnd), never the journal header's.

Tests: `tests/Modules/PosImport/` (`test_register_audit.py`,
`test_late_files.py`).
