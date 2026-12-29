# DineroBook Processor and DineroBook Manager (Windows)

The store PC side of Gilbarco imports, replacing the Python site agent
(`agent/`) for new installs (owner, 2026-11-18). **DineroBook
Processor** is a Windows service (`DineroBookProcessor`) that sends
every file Passport writes to its BOOutbox folder to DineroBook.
It can read Passport's second folder, BOInBox, at the same time (see
"Two folders side by side").
**DineroBook Manager** is its window: connect to DineroBook, and
install and look after the service. Everything else is behind
**Advanced settings**, which opens with the superadmin's code.

No screen and no log says where the register is read (owner,
2026-12-27; see "What the screens and the log do not say"). This file
uses Passport's own folder names; the switches are named here as the
screen names them.

It works the way the owner's LdPosService does (owner, 2026-11-19):
BOOutbox is always a **network share**, the service runs as
**NetworkService**, and **nobody at the store types an id, a name or a
password** — not for Windows, not for DineroBook. The PC is connected
with a one-time code made on dinerobook.com and scanned with the
store's barcode scanner.

The server does all the parsing and keeps every file raw, so the
Processor needs no update when parsing improves.

```mermaid
flowchart TD
  P[Gilbarco Passport writes a file] --> B[BOOutbox network share]
  B -. also read by .-> M[Modisoft / LdPosService]
  B --> W[Collector: watcher + a listing every 5 s]
  W -->|"nobody is writing it any more"| I[Copy to this PC's inbox<br/>state\inbox]
  W -. "only if 'Delete files from the register' is on" .-> D[Delete the original from BOOutbox]
  I --> E[Engine: each file goes at once,<br/>as it came, many at a time]
  E --> S[(dinerobook.com<br/>POST /posimport/agent/upload)]
  S -->|200 accepted / duplicate| OK[sent.txt]
  S -->|5xx, network, 429| R[Waits in the inbox, tried again]
  S -->|422 with a message| X[skipped.txt]
  OK --> F{"'Delete files from the temp folder'?"}
  X --> F
  F -->|on, the default| DEL[Inbox copy deleted]
  F -->|off| ARC[Kept in state\archive\YYYY-MM-DD]
```

## Parts

| Folder | What |
|---|---|
| `Processor/` | The service (`DineroBookProcessor.exe`): a .NET Worker Service with `UseWindowsService()`, plus `--console` for testing. |
| `Manager/` | The window (`DineroBookManager.exe`, WinForms). |
| `Processor.Core/` | Everything both do, without the service or the window: the pipeline (`ProcessorEngine`), the business-day rules (`UploadScheduler`, `BusinessDateReader`), the ledger, the upload answers, the rate pacer, the agent key on disk (DPAPI), the connect call (`Connect/`), the network-path rules (`FolderCheck.cs`: `ServiceFolder`, `WindowsDriveMap`), and `ServerContract.cs`, the server values copied by hand. |
| `Processor.Tests/` | xUnit tests for `Processor.Core`. |
| `../DineroBookProcessor.sln` | Opens all four in Visual Studio. |

`tests/Modules/PosImport/test_processor_contract.py` (server side)
reads `ServerContract.cs` and fails when a limit, a path or an answer
field there no longer matches the server.

## What the Processor does

- **Sends every file** in the folder as it is: the journal (`PJR`),
  the movement reports (`FGM`, `ISM`, `MCM`, `MSM`, `TLM`, `TPM`) and
  anything else Passport writes there. No name or extension filter
  (owner, 2026-11-18); the server keeps each file raw and reads what it
  knows. Only hidden / system files (half-written temp files) and
  subfolders are left out.
- **Copies each file to this PC the moment it is complete, and sends
  from there** (`OutboxCollector`, owner, 2026-11-20). Modisoft's
  service, which stores run beside DineroBook while the two are
  compared, copies every file away and deletes it from BOOutbox within
  moments; the owner's LdPosService copies at once and runs beside it at
  50+ stores. So:
  - a **watcher** (`OutboxWatcher`, a FileSystemWatcher on the share)
    reports each new file the moment it appears, and the folder is still
    **listed every poll** (5 s, `pollSeconds`) in case the watcher
    missed one;
  - the watcher is checked on every pass and **made again, at most
    every 30 seconds**, when it failed, when the share came back after
    being unreachable (a watcher on a dropped share is dead even when it
    says nothing), or when a listing finds a new file the watcher still
    has not reported 2 seconds later (timed by this computer's clock,
    never the file's time: Passport's clock may be off). Store PCs are
    often on Wi-Fi, where the
    network drops; nothing is lost meanwhile, because the listing goes
    on every 5 seconds;
  - a file is copied once **nobody is writing it**: it is opened for
    reading while refusing other writers, so "Passport still has it
    open" fails and is tried again every 250 ms (for 2 minutes, then
    the next listing). Readers and deleters (Modisoft) are never in the
    way. Empty and hidden files wait. In BOInBox a writer is not refused
    (below);
  - the copy is written beside the inbox (`state\inbox\.incoming`) and
    moved in whole, then the name goes in that day's
    `state\collected\YYYY-MM-DD.txt` (`DailyLedger`, one file a day so
    none grows forever). A file that stays in BOOutbox is copied once a
    run, and once more after the next start (below);
  - with thousands of files waiting a pass stops after 1.5 seconds, so a
    file the watcher sees meanwhile is copied before the rest;
  - a file that leaves BOOutbox before it could be copied (another
    program took it first) is written in the log.
- **BOOutbox is not changed unless the store says so.** With
  **Delete files from the register** off (the default), Passport's
  files are only read. On (Advanced settings, after a warning), each
  original is deleted once its copy is safe — the way Modisoft's
  service works — for a store where DineroBook is the only program
  reading the folder. The switch is asked before each delete, so turned
  off, not one more goes, and nothing is ever deleted in a folder named
  BOInBox, even one typed in the BOOutBox box. A delete that fails (the share does not let this
  PC change files) is written in the log, and the Manager says that
  cleaning up does not work; the copy is sent anyway and the original
  stays.
- **Sends from the inbox at once, as files came** (owner, 2026-11-20).
  An inbox file is whole, so it goes the moment it lands (the collector
  wakes the sender): no business-day order, no waiting on another file,
  no settling. DineroBook puts each file in its tables as it comes and
  works out a day from the events' own start and end times. Many go at
  once; the only limit is the server's (the pacer below), so a burst of
  10 files reaches the server within about 3 seconds.
  Once DineroBook accepted it (or refused it for good), its inbox copy
  is dealt with as **Delete files from the temp folder** says (Advanced
  settings, `deleteFromInbox`, `InboxFiles`): on (the default) it is
  deleted; off, it is moved to `state\archive\YYYY-MM-DD\` (the
  PC's local day) and kept there as a backup. Moved, not left in the
  inbox, so the inbox only holds files still to send. A refused file is
  always kept in the archive: it may be the only copy left. A file that
  goes again after a start is not kept a second time.
- **Every start sends every file once more** (owner, 2026-12-28): what
  is still in the folder goes again, and DineroBook alone keeps a file
  from counting twice (see "When the service starts" below).
- **No fixed number at once.** A store with 2–4 registers writes
  several files at the same moment, and they all go together; the
  server's rate limit (the pacer below) is the only limit (owner,
  2026-11-18). A slow or failing file never holds up any other; it waits
  in the inbox and is retried on its own (5 s, 15 s, 1 min, 5 min, …).
  Every wait counts time that passed (`SteadyTime`), so setting the
  computer's clock back delays nothing.
  (`patterns` and `maxConcurrentUploads` left in an older settings.json
  are ignored.)
- **Send to DineroBook can be off: collect only** (owner, 2026-11-20).
  The **Send to DineroBook** switch in Advanced settings
  (`sendToDineroBook`, on by default). Off, files are still copied into the temp folder
  (`state\inbox`) the moment they are complete, but nothing goes to the
  server and no connection is needed. The Windows service card says that
  sending is turned off, and **Open temp folder** shows the files. The owner uses this
  to gather files from any Passport folder, BOInBox too (every file is
  copied, whatever its name). Turned on again, the files waiting in the
  temp folder are sent, with no question asked (owner, 2026-11-21), then
  every file still in the Passport folder once more, as after a start.
  BOOutbox itself can hold files that are not register files: DineroBook
  keeps such a file with its error (Developer tab; a PDF with none) and
  puts nothing in its tables, so it does no harm.
- **What "5 seconds" is.** `pollSeconds` in settings.json (default 5,
  allowed 2–300): how often the collector lists BOOutbox as the
  watcher's safety net, and how often the sender looks at the inbox when
  nothing woke it sooner. It is not a wait before sending: a file the
  watcher reports is copied at once and sent at once.
- **Business-day order is only for a folder read directly** (tests).
  `UploadScheduler` with `inOrder: true` sends older business days
  first and holds later days while an earlier one is on its way, for a
  server that booked day D as soon as a later day's file arrived. The
  service never runs that way any more.
- **Two loops side by side** (`FolderLane`): collecting and sending each
  run on their own, so a share that hangs never holds up files already
  copied, and a slow upload never holds up copying.
- **Never hangs on a dead share.** A call to a network share that went
  away does not fail, it waits — the owner's LdPosService logs showed
  12–16 minutes. So every call has a time limit: listing the folder
  20 s, reading a file's business day 20 s, reading a file to send it
  60 s, the Manager's **Check** 10 s. When one runs out the log says
  "Cannot read the register: … did not answer within N seconds",
  nothing is lost, and the next poll tries again. A listing still out
  when the next one is due is waited on again, never started twice, and
  no file is copied until the folder can be listed again, so a dead
  share does not pile up stuck threads. Stopping the service never
  waits for such a call.
- **Paced under the server's limit** (`120/minute;6000/hour`): up to 8
  uploads at once, refilled at 5,000 an hour, never more than 100 in a
  minute. A first run in a folder with years of files takes a day or
  so, a day at a time; new sales show up once it has caught up.

### Two folders side by side: BOOutBox and BOInBox

BOInBox is what a back office (Modisoft, for example) writes for
Passport to take in: item changes, fuel prices, report requests. With
**Send back office changes too** on (Advanced settings, `readBoInBox`,
`boInBoxFolder`; off by default; owner, 2026-12-25) those files go to DineroBook as well.
They are shown in Developer → Files → BOInBox and book nothing.

- **One service, two `FolderLane`s, nothing shared that can be waited
  on** (owner: "neither may hold up the other"). Each has its own copy
  loop, send loop, watcher, temp folder, lists, retries, pauses and
  status file (`state\boinbox\`, `DataPaths.ForBoInBox`), and its own
  upload address, `POST /posimport/agent/upload-boinbox`, which the
  server counts against its own `120/minute;6000/hour`. Files of both go
  at the same moment. `FolderLaneTests` stops one folder (dead share,
  uploads that never end, a 429) and checks the other keeps going.
- **BOInBox is only read.** Nothing is ever written or deleted there;
  "Delete files from the register" is about BOOutBox alone.
- A program writing there is not refused (it is another back office's
  file for the register). The copy is taken at once and kept when the
  file is still the same a second later, or gone by then; changed, it is
  copied afresh.
- The same folder given for both is refused by Save, and the service
  does not read BOInBox while that is so.
- A file another program takes away before it could be copied counts as
  **Missed**, as in BOOutBox.
- **A name is taken once a run.** A back office that used one file name
  again and again in BOInBox would have only the first one sent until the
  service starts next (Modisoft's names do not repeat).
- Turned on or off, or given another folder, it takes effect within a
  few seconds, with no restart.
- In the log each line starts with `[Register]` (BOOutBox) or `[Back office]` (BOInBox)
  ([Reading the log](#reading-the-log)).

Each answer of `POST /api/v2/posimport/agent/upload` (and
`upload-boinbox`, the same answers):

| Answer | What happens |
|---|---|
| 200 | Done: in the ledger. Logged as `staged`, `duplicate` or `parse_error` (the server keeps the file and re-reads it after a parser fix). |
| 401 | The key was refused. Stops sending, the status says "connect again in DineroBook Manager", and it looks again every 5 minutes, at once when a new key is saved. |
| 402 / 403 | The store is closed to uploads (lapsed, frozen, disabled). Files wait; it looks again every 5 minutes. |
| 422 with a message | That file cannot go (too large, no name): recorded in `skipped.txt`, not tried again until the service starts next. |
| 422 from the request check | The server no longer takes this version's upload format. Nothing is skipped; the status asks for an update. |
| 429 | Too many requests: everything pauses a minute. |
| 3xx | Followed only between `dinerobook.com` and `www.dinerobook.com` (`SameSite`; live sends the first to the second). Any other redirect is reported, never followed, so the key goes nowhere else. |
| 5xx, network, anything else | That file is tried again: 5 s, 15 s, 1 min, then every 5 min; the other files go on. Never dropped. After 3 failures of the same file it is an Error in the Event Log ("Stuck on …"). Two uploads colliding on the server come back as a 5xx too; the retry then finds the file staged (`duplicate`), which counts as sent. When 4 different files fail with none going through in between (DineroBook or the network is down) it sends one file at a time on the same ladder, the files taking turns, until one goes through, and the status keeps saying so. One bad file alone never slows the others; the status shows it as "File stuck". |

Files over the server's 4 MB, or with names over 120 characters, are
skipped without sending (logged).

## On the store PC

Windows 10 or 11, 64-bit, on the back-office PC that opens Passport's
BOOutbox share, `\\10.5.48.2\XMLGateway\BOOutBox` at Gilbarco sites
(the Manager starts with that path filled in).

1. **Get the two programs.** GitHub → Actions → *DineroBook Processor*
   → the latest run on `main` → Artifacts → `DineroBookProcessor`. Unzip
   `DineroBookManager.exe` and `DineroBookProcessor.exe` into one folder
   (Downloads is fine: Install copies them to
   `C:\Program Files\DineroBook\Processor\`).
2. **SmartScreen.** v1 is not signed, so Windows says "Windows
   protected your PC" the first time: **More info → Run anyway**.
3. Open **DineroBookManager.exe** and choose **Restart as
   administrator** (setup changes the computer; looking works without
   it).
4. **1. Connect to DineroBook.** On dinerobook.com (any device, signed in as
   someone with the Register connection permission — the store's
   Admin), open **Account → Devices** and, under Register computers,
   press **Connect a computer**. It
   shows a code and its barcode, good for 10 minutes and one use, and
   the store it is for. The Manager has no sign-in and asks for no
   store: someone with several stores picks the store on DineroBook
   (after signing in, or Switch store) and the code carries it. In the
   Manager choose **Connect…** and scan the barcode with the store's
   scanner (it types the code and presses Enter), or type the code.
   The Manager gets the store's upload key and keeps only that key. No
   username, no password. Connecting again revokes the computer's
   previous key.
5. **2. Windows service**: **Install / Update**. It installs as
   NetworkService, starts, and starts with Windows from then on
   (delayed start; Windows restarts it after 1 minute, again after 1,
   then every 5 if it stops).

   Install / Update also puts a **DineroBook Manager** shortcut on the
   desktop. From then on, open the Manager from that shortcut: it
   opens with administrator rights and without the Windows prompt, so
   "Restart as administrator" is needed only the first time. This is
   the owner's LdPosService way (`Disable-RunExeAsAdmin.bat`), built in
   (`NoPromptLaunch`):
   - a scheduled task `DineroBook\Manager` starts
     `C:\Program Files\DineroBook\Processor\DineroBookManager.exe
     --from-task` "with highest privileges";
   - the task only runs from the shortcut (`schtasks /Run`), never by
     itself, and only for the Windows user who clicked Install. Windows
     never ends it, and starts it on battery too;
   - opening that Program Files copy directly goes through the task
     too. UAC itself is not changed.

   The task starts the copy in **Program Files**, never one in
   ProgramData or Downloads. Only administrators can change Program
   Files. Every user may add files to ProgramData, and a file planted
   beside a program that starts with administrator rights would run
   with them too. Uninstall removes the task and the shortcut.

   That is all a store does: both of Passport's shares are filled in.
   When the service runs and something is wrong, a yellow box on this
   card says what it is and what to do (`StatusWords.cs`, chosen by the
   state and the code). **Test connection** checks the address and the
   key without sending a file.

### Advanced settings, for support

**Advanced settings…** asks for a code (owner, 2026-12-27): one code
for every store computer, which the superadmin sees in **Account →
Devices → Advanced settings code** (a staff role can be given it too).
It then adds two pages, **Advanced settings** and **Log**, until
**Close advanced settings** or until the window closes.

- **Register**: **Check**, **Change address…** (a mapped drive,
  `Z:\BOOutBox`, is saved as its network path,
  `\\10.5.48.2\XMLGateway\BOOutBox`: the service never sees the
  person's drive letters; it shows the address chosen before) and
  **Send back office changes too**. A PC
  that already had the service needs **Install / Update** once before
  it can read BOInBox.
- **Sending and files**: what is sent and deleted, the DineroBook
  address (leave it at `https://dinerobook.com`), the temp folder and
  Clear cache. **Save settings** is always at the bottom, and green
  while something is not saved.

The code is not in the program or on the computer: the Manager asks
DineroBook whether it is right (`AdvancedCodeClient`,
`POST /posimport/agent/advanced-code`, 10 tries a minute), so without
internet they stay closed. When the saved DineroBook address cannot
answer, the usual one is asked, because a wrong address is put right
there. **Make a new code** on the same page ends the old one on every
computer at once. It keeps a store's people out of the settings; it is
not a lock against an administrator of that computer.

### The account the service runs as

Always **NetworkService** (`NT AUTHORITY\NetworkService`), the account
the owner's LdPosService uses on store PCs. It reaches the BOOutbox
share as this computer, so there is no Windows account or password to
type, and nothing to redo when someone's password changes. An install
made by an older Manager (Local Service or a typed-in account) moves to
NetworkService on **Install / Update**; the Windows service card says
so. **Check** in Advanced settings runs as you, not the service: when the
service itself cannot read the share, the card says "The register cannot
be read right now", and the log says why.

### When the service starts

The owner's choice (2026-12-28, "Har restart par"): every start or restart
sends every file still in the folder once more. DineroBook answers
`duplicate` for what it has, so nothing counts twice. The service sends at
most 5,000 files an hour, so a folder of 87,000 takes about 17 hours after
each start. That must never hold up a sale: a file that was never copied
before always goes ahead of the ones that go again. The lists
(`collected`, `sent.txt`, `skipped.txt`) say which is which, and stop
nothing any more. Without them (a first install, or after **Clear cache**)
every file is new: they go oldest first, and a new sale waits its turn.

| What happens | What is right | Test |
|---|---|---|
| A file went before, is still in the folder, the service starts | It goes once more | `CollectorTests.Every_start_takes_every_file_once_more`, `EngineInboxTests.After_a_start_a_file_goes_once_more` |
| The same run goes on | It does not go a third time, whatever the listing shows every 5 seconds | the same two |
| Files came while the service was stopped | They go first, however old | `CollectorTests.New_files_are_taken_before_the_ones_that_go_again`, `EngineInboxTests.A_new_file_goes_before_the_ones_that_go_again` |
| A sale is made while thousands go again | It goes next | `EngineInboxTests.A_new_file_goes_before_the_ones_that_go_again` |
| 87,000 files in the folder | At most 200 of them wait in the temp folder (`RepeatsAhead`): a start does not copy them all at once onto a store's old disk | `CollectorTests.Files_that_go_again_are_copied_a_few_at_a_time`, `CollectorTests.In_the_back_offices_folder_too` |
| The service stops halfway | The next start begins again; a new file is not lost, and what waits in the temp folder is not copied twice | `CollectorTests.A_stop_halfway_loses_no_new_file`, `CollectorTests.A_copy_still_waiting_is_not_taken_again` |
| Another program took the file meanwhile | Nothing to send and nothing missed: it went before | `CollectorTests.A_file_that_went_before_and_is_gone_is_not_missed` |
| DineroBook refused the file for good (422) | Asked once more, in case it takes it now | `EngineInboxTests.A_refused_file_is_asked_once_more_after_a_start` |
| DineroBook trips over a few files (500) while thousands go again | Those few wait on their own ladder and are named as stuck; the rest go on | `EngineInboxTests.Bad_files_are_not_tried_without_end_while_others_go_again` |
| **Delete files from the temp folder** is off, or the file was refused | The archive keeps one copy, not one a start; and always one, also when it was cleaned by hand or the move there failed: with the original deleted it is the only one left | `InboxFilesTests.The_archive_keeps_a_file_once_and_whenever_it_has_none`, `EngineInboxTests.A_copy_the_archive_did_not_get_is_kept_after_a_start` |
| **Delete files from the register** was turned on since | Copied again, then deleted there, at once for the ones still in line, the rest after the next start; the question on turning it on says so | `CollectorTests.With_delete_on_what_goes_again_is_deleted_too` |
| **Send to DineroBook** is off | Nothing is collected again: those files are taken away by hand | `CollectorTests.With_sending_off_nothing_is_collected_again`, `CollectorTests.Turned_off_what_still_waits_to_go_again_is_left` |
| It is turned on again | As after a start: what waits in the temp folder goes first, oldest first (thousands collected for days hold a new sale up until they are through); then the folder once more, a new sale ahead of it | `CollectorTests.Turned_on_again_is_like_a_start`, `EngineInboxTests.Turned_on_again_a_file_goes_once_more`, `FolderLaneTests.A_new_file_goes_before_the_ones_collected_with_sending_off` |
| Old files that cannot be copied | To the back of the line: 200 of them do not stop the rest | `CollectorTests.Old_files_that_cannot_be_copied_do_not_stop_the_line` |
| The lists | Do not grow with a start; "today" counts a file once | `CollectorTests.Every_start_takes_every_file_once_more`, `EngineInboxTests.After_a_start_a_file_goes_once_more` |
| BOInBox | The same, on its own | `FolderLaneTests.A_restart_sends_every_file_of_both_folders_once_more` |

A file a superadmin deleted in **Developer → Files** comes back there if it
is still in the store's folder.

### Moving from the Python agent

Stop the old agent first (its Task Scheduler task or NSSM service), or
both upload every file. The old files go once more and come back
`duplicate`, which is harmless but takes hours on a big folder. For new
sales to go ahead of them: after Install, **Stop** the service, copy the
agent's `uploaded.txt` to
`%ProgramData%\DineroBook\Processor\state\sent.txt` (same format), and
**Start** it (the whole folder is still copied to this computer first).
The old key keeps
working until revoked: revoke it in DineroBook, **Account → Devices →
Register computers** ("Revoke this computer").

## Files on the PC

All under `%ProgramData%\DineroBook\Processor\`, set up by Install:

| File | What | Who may write |
|---|---|---|
| `settings.json` | Passport folders, DineroBook address, which store and key (not the key itself) | Administrators |
| `agent-key.bin` | The store's upload key, DPAPI-encrypted for this PC; readable only by SYSTEM, Administrators and the service | Administrators |
| `state\inbox\` | Each Passport file, copied the moment it is complete; deleted once DineroBook has it. A copy waiting here is sent after a restart | the service |
| `state\collected\YYYY-MM-DD.txt` | Files copied from BOOutbox for the first time that day (name, time), one file a day. A name in any of them waits behind the new files after a start. Old days may be deleted by hand | the service |
| `state\archive\YYYY-MM-DD\` | Sent files kept on this PC, with **Delete files from the temp folder** off, and every refused file. Nothing clears it: delete old days by hand when the disk needs room | the service |
| `state\other-store\{store}-{time}\` | Files still waiting when this PC was connected to another store. Never sent; delete by hand once nobody needs them | the Manager, as administrator |
| `state\sent.txt` | Files DineroBook accepted (name, time, outcome). Safe to delete: the server keeps one copy per file name, so a resend comes back `duplicate` | the service |
| `state\skipped.txt` | Files refused for good, with why | the service |
| `state\status.json` | What the service is doing, for the Manager | the service |
| `state\boinbox\` | The same again for BOInBox: `inbox`, `collected`, `archive`, `sent.txt`, `skipped.txt`, `status.json` | the service |
| `state\logs\processor-YYYYMMDD.log` | One log a day, seven days kept, today included (owner, 2026-12-25): the first line of a new day deletes the older files. Errors also go to the Windows Event Log | the service |
| `state\logs\manager-YYYYMMDD.log` | What was done in DineroBook Manager that day and what failed (install, connect, save), kept the same way | the Manager, as administrator |
| `state\running.txt` | There while the service runs; deleted by a normal stop, so a run that ended any other way is reported at the next start | the service |

The four on/off settings (Send back office changes too, Send to DineroBook and the
two deletes) are switches (`ToggleSwitch`, a `CheckBox` drawn as a
switch, owner 2026-11-20).

**The window's look** (owner, 2026-12-25: "user friendly", industry
standard) is in one file, `Manager/Theme.cs`, after Microsoft's design
rules for Windows apps:
- every size goes through `Theme.Px`, so nothing is cut off on a screen
  set to 125% or 150%; text is 13 px or more, buttons and boxes 40 px
  high;
- a state is always a word on its colour, never the colour alone; only
  the next step on a page is green;
- wrapped text stands in a `Stack` or `Card`, which measures it at its
  real width; show or hide a part with `.Show(bool)`, not `Visible`;
- with Windows' high contrast on, Windows' own colours are used.

**Clear cache** (Advanced settings, `StateCache`). The three lists —
`sent.txt`, `skipped.txt` and `collected\*.txt` — only grow, and the
service reads them all into memory when it starts. A line is about 60
bytes (Passport names are 29 characters). A store writing 2,000 files a
day adds about 120 KB a day to each list: about 44 MB a year, and about
440 MB in ten years. With `sent.txt` and `collected` together that is
about 880 MB on disk, and the service would hold about 1.6 GB in memory.

The button stops the service, deletes those lists (both folders') and
starts it again.
Settings, the key, the logs, the inbox (files still to send) and the
archive stay. A file still in BOOutbox or the inbox goes once more, and
DineroBook answers `duplicate` for the ones it already has, so nothing
is counted twice. Unlike a plain restart, every file then counts as new:
all are copied at once, and a new sale waits its turn behind them.

### Reading the log

One problem is one line, with its code in square brackets behind the
words (owner, 2026-12-25). The Log page (behind the Advanced settings
code) shows it; **Open log folder**
finds the file to send us, and **Only problems** leaves out the rest.

```
2026-12-25 09:14:02.118 ERROR [Back office] Cannot read the register: Access to the path is denied. [Windows 5]
2026-12-25 09:15:40.310 WARN  [Register] Could not send PJR001.XML: DineroBook answered with an error [HTTP 500, request 3f0c…] Trying it again in 5 second(s); the other files go on.
```

| Code | What it means |
|---|---|
| `Windows 2`, `3` | The file, or the folder, is not there |
| `Windows 5` | Access denied: the share does not let this computer in |
| `Windows 32` | Another program holds the file open |
| `Windows 53`, `64`, `67` | The Passport computer, its connection or the shared folder cannot be reached |
| `Windows 384` | The Passport computer only shares over SMB1, which Windows refuses |
| `Windows 1272` | This computer's Windows does not open a share without a sign-in (guest) |
| `Windows 112` | This computer's disk is full |
| `Windows 1326` | The Passport computer refused the sign-in |
| `Windows 10060`, `10061`, `11001` | The internet: no answer, refused, or the address was not found |
| `HTTP 401` | The key was refused: Connect again |
| `HTTP 402`, `403` | The store is closed to uploads |
| `HTTP 429` | Too many uploads; it carries on by itself |
| `HTTP 500` and up, `request …` | DineroBook's own problem; the request number finds it in the server's log |
| `timeout` | No answer within the time limit |

`[Register]` is BOOutBox and `[Back office]` is BOInBox.

The Manager says under a problem what to do about it (`Advice.cs`): in
the yellow box of the Windows service card, and below **Check**, **Test
connection** and **Connect**. The log keeps to the one line.

### What the screens and the log do not say

Where the register is read is ours to know (owner, 2026-12-27). So no
page, message or log line names BOOutBox, BOInBox, XMLGateway, Passport's
folders or a network path: `PlaceNames.Hide` takes them out of whatever Windows or an
older log says, and `PlaceNamesTests` reads our own sentences in the code.
**Change address**, behind the code, shows an address that a person chose, in
its box and in Browse, so that they find their own choice again (owner,
2026-12-28). The one the program came with is not written there, since
somebody at the store may be typing the code, unless it was just chosen by
hand (`PlaceNames.ToShow`). To go back to it, type it: it is at the top of
"On the store PC". Only `settings.json` on the computer holds it, since the
service has to read it: the code locks the window, not that file, which
an administrator of the computer can always open.

A line that says "Unexpected error" also ends with where in the code it
happened (`at OutboxCollector.Collect:312 < …`), which is why the two
programs are published with their line numbers inside
(`DebugType=embedded`). "The last run ended without closing" comes right
after "started" at the next start, after a power cut, a crash or a service that was ended.
In the code every message goes through `Faults` (`Faults.cs`), and
`FaultTests` fails on a bare `ex.Message`.

Errors also go to the Windows Event Log (Application, source
"DineroBook Processor"). No password and no sign-in token is ever kept,
and the key never appears in a log, the status or a message. The
Processor opens no network port.

**Connect again** issues a new key and revokes the old one. Connected to
another store than before, the service is stopped for a moment, the lists
are cleared and the files still waiting are put aside (`OtherStore`):
one store's files never go to another. **Uninstall**
removes the service and its program file; it can also delete the saved
key (revoke it in DineroBook too). The data folder stays.

A damaged `settings.json` changes nothing: the service goes on with what it
read before, or does nothing when it has just started, until someone looks at
Advanced settings and chooses **Save settings** (the damaged one is kept
beside it). Until then the code is asked at the usual DineroBook address.

## Testing without installing

```powershell
DineroBookManager.exe --data-dir C:\temp\proc-test
DineroBookProcessor.exe --console --data-dir C:\temp\proc-test
```

`--data-dir` uses a test folder instead of ProgramData: connecting and
settings work without administrator rights, and the key file there
also admits the person who ran the Manager, so the `--console`
Processor started by the same person can read it. Point the address at
a test server on this computer (`http://localhost:<port>`; plain http
is accepted only for localhost). Never test with a real store's key.

## Build

`.github/workflows/dinerobook-processor.yml` builds with warnings as
errors, runs the tests and publishes both .exe files on every change
here. By hand on Windows with the .NET 8 SDK:

```powershell
dotnet test desktop/windows/Processor.Tests/Processor.Tests.csproj
dotnet publish desktop/windows/Processor/Processor.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:EnableCompressionInSingleFile=true -p:DebugType=embedded -o publish
dotnet publish desktop/windows/Manager/Manager.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:EnableCompressionInSingleFile=true -p:DebugType=embedded -o publish
```

## Rules for changes

- Passport's files are read only (list, open, read, close) unless the
  store turned on **Delete files from the register**; then only the
  collector deletes, and only after the copy is in the inbox and in
  the day's collected ledger. The engine never touches BOOutbox.
- BOInBox is never written to and never deleted from, and the two
  folders share nothing one could wait on (`FolderLane`).
- Copy a file the moment it is complete (watcher + listing): another
  back office may take it away within seconds.
- Never drop a file; only a 422 with a message from the route itself is
  not tried again before the next start.
- Every start sends every file in the folder once more, new files first
  ("When the service starts").
- From the inbox, every file goes at once as it came — no business-day
  order and no waiting (owner, 2026-11-20). `BusinessDateReader`
  (whose event kinds the contract test compares with the server's)
  only orders a folder read directly.
- A watcher alone is never trusted: the folder is listed every poll,
  and the watcher is made again (at most every 30 s) when it failed,
  when the share came back, or when it missed a file.
- A server value used here goes in `ServerContract.cs` and its check in
  `test_processor_contract.py`.
- The key never reaches a log, the status, a message or a generated
  `ToString` (the classes holding secrets are not records for that
  reason). The Manager keeps nothing from connecting but the key.
- Nobody types an id, a name or a password: the service runs as
  NetworkService, and the Manager connects with a one-time code.
- Every call to the Passport folder has a time limit (`PassportFolder`).
- Setup that changes the machine (key, settings, service) needs
  administrator rights; viewing does not.
- The first page holds what a store needs (Connect, Windows service);
  anything else goes behind the Advanced settings code, which only the
  server knows. No screen and no log says where the register is read.

## Not yet

- A signed installer (SmartScreen warns until then), automatic updates,
  32-bit and ARM builds.
- A proxy setting: the service follows its own account's Windows proxy
  setting, which for NetworkService means a direct connection.
