# DineroBook Processor, DineroBook Manager and Check Desk (Windows)

> Loaded automatically when Claude reads a file anywhere under
> `desktop/windows/`. `Processor/`, `Processor.Core/`, `Manager/` and
> `Processor.Tests/` are DineroBook Processor (the Windows service that
> replaces the Python `agent/` for new installs) and DineroBook Manager
> (its window). `CheckDesk/`, `CheckDesk.Core/` and `CheckDesk.Tests/`
> are the Check Desk app: for it read [`README.md`](README.md) instead.

## Processor and Manager: what every change keeps

The reasons are in [`Processor/README.md`](Processor/README.md): read
it first. A `.cs` file named below is in `Processor.Core/`.

- BOOutbox is a network share (a folder on this computer is taken
  with a note that Passport's is normally the share), the service
  runs as NetworkService, and nobody types an id, a name or a
  password: the Manager connects the computer with a one-time code.
- Passport's files are only read unless the store turned on "Delete
  files from the register" (default off). Then only `OutboxCollector.cs`
  deletes from BOOutbox, once the copy is in the inbox and the day's
  collected ledger. The engine never touches BOOutbox.
- BOInBox (read when "Send back office changes too" is on) is never written to or
  deleted from, and its files book nothing. Neither folder waits on
  the other: they share nothing one could wait on (`FolderLane.cs`).
- Each file is copied to this computer's own inbox the moment it is
  complete (watcher plus listing) and sent from there: another back
  office (Modisoft) may take it away within seconds.
- Never drop a file; only a 422 with a message from the route itself
  (`UploadAnswers.cs`) is not tried again before the next start.
- Every start sends every file still in the folder once more (owner,
  2026-12-28): DineroBook keeps a file from counting twice, the lists
  here only say which files are new. A new file always goes before
  them; the cases are in the README, "When the service starts".
- From the inbox every file goes at once as it came, no waiting and no
  business-day order: `BusinessDateReader.cs` (the contract test
  compares its event kinds with the server's) only orders a folder
  read directly.
- A watcher alone is never trusted: the folder is listed every poll,
  and the watcher is made again (at most every 30 s) when it failed,
  when the share came back, or when it missed a file.
- A server value used here (a limit, a path, an answer) goes in
  `Processor.Core/ServerContract.cs`, and its check in
  `tests/Modules/PosImport/test_processor_contract.py`.
- The key never reaches a log, the status, a message or a generated
  `ToString` (classes holding secrets are not records). The Manager
  keeps nothing from connecting but the key.
- No page, message or log line says where the register is read (owner,
  2026-12-27): no folder of Passport's, no network path (`PlaceNames.cs`;
  `PlaceNamesTests` reads our sentences), nor the status file. "Change
  address" shows, in its box and in Browse, an address that a person
  chose (owner, 2026-12-28); the one the program came with only while
  the person who chose it by hand is there (`PlaceNames.ToShow`).
- The Manager's first page is Connect and the Windows service, nothing
  else (owner, 2026-12-27). Settings and the log are behind "Advanced
  settings": one code for every computer, shown to the superadmin in
  Account → Devices, never in the program: the server is asked
  (`AdvancedCodeClient.cs`). The Manager has no sign-in; the connect
  code carries the store.
- Every Passport folder call has a time limit (`PassportFolder.cs`).
- Setup that changes the machine (key, settings, service) needs
  administrator rights; viewing does not.
