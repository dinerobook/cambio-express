# PosImport — the register's files (Retail)

> Loaded automatically when Claude reads a file in this folder. The
> Windows side is `desktop/windows/Processor/README.md`; what a day
> close does to the books is `api/Modules/StoreBook/CLAUDE.md`.

An upload is two steps, each its own commit, in
`Controllers/__init__.py`: **stage** (the file and its transactions are
stored, nothing is lost whatever comes next), then
`book_after_upload` (`Services/agent.py`), which holds the store's row
(`lock_store`) while it books, so two uploads at once cannot leave a
transaction behind.

- **It is a transaction, never a "ticket"** (owner, 2026-12-16 and again
  2026-12-26): Passport's name is TransactionID, the page is
  Retail → Transactions, the figure is its "Transaction number".
  "Ticket" is only a request to Support (UI-STANDARDS §10;
  `consistencyGuards.test.ts` fails on it in any other English or
  Spanish string of the SPA's word tables).
- **A transaction is known by its number, date and time to the second**
  (`transaction_key` in `Services/naxml.py`), on any register (owner,
  2026-12-26). The number alone comes again (it starts over after 9999)
  and two can begin in one second. A second file with the same key never
  counts; with other content it is shown on Developer → Files. The
  Windows program knows only file names and sends every new one: the
  server decides.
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
- **Two codes for the Windows app, both shown in Account → Devices**
  (`Services/pairing.py`, `Services/advanced_code.py`). A store's
  connect code works once, for 10 minutes, and carries the store (its
  answer names it, for people with several stores). The **Advanced
  settings code** (owner, 2026-12-27) is one for every store computer:
  worked out from the server's secret and a random mark, so the
  database alone does not give it; only `sa_advanced_code` sees it,
  only a POST ("Make a new code", audited) changes it, and `POST
  /posimport/agent/advanced-code` (public, rate limited) says whether a
  typed one is right.
- **One store's register uploads are staged one after another**
  (`wait_for_staging`, a Postgres lock of its own, not the store's row):
  two uploads at once must not both miss the other's transaction.
- **Whether a day is booked is asked after the lock, never decided at
  staging**: another upload may be booking it that very moment. Staging
  only notes which days a file touches (`rebook_days`, `redate_day`,
  `days`).
- **A transaction that comes after its day was booked re-books that day**
  (`mark_late_day` at staging). One whose department number was not set
  up yet is booked when the number is added (`book_late_after_mapping`,
  called by DayClose).
- **A day books with what can be read.** A file that cannot be read is
  kept and shown on Developer → Files; it stops no day. Sent again, a
  copy with more readable transactions replaces it. One bad transaction in a combined file does not
  drop the others.
- **A PDF is kept and is no failed file** (`IS_PDF`, owner, 2026-12-28):
  Passport also writes the day's report as `StoreClose….pdf`. It has no
  day and no error, and Developer → Files shows it as "Kept", never in
  "Not imported".
- Only the dates a day was or is shown on are rebuilt. The drawer count
  and its note stay on the date they were typed on.
- **A day close report is sent more than once** (the register sends the
  last closes again under new file names): its rows are replaced, never
  added, and the copy the register SENT last counts, whichever arrives
  last (`sent_later` in `Services/movement_ingest.py`; owner,
  2026-12-28). Every case and its test:
  [`SCENARIOS.md`](SCENARIOS.md).
- **Training mode is no sale** (`counts_toward_sales`, and its SQL twin
  in `Services/transactions.py`): the transaction is listed, no total counts
  it. Change both together.
- Deleting old files (Developer → Files) leaves out what still holds
  transactions of a day not booked, or of an open day.
- An event's date and time are EventStartDate / EventStartTime (or
  EventEnd), never the journal header's.

Tests: `tests/Modules/PosImport/` (`test_register_audit.py`,
`test_late_files.py`).
