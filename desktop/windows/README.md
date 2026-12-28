# DineroBook Check Desk (Windows)

> This folder also holds **DineroBook Processor** and **DineroBook
> Manager**, the Windows service that sends Gilbarco Passport's BOOutbox
> files to DineroBook: see [Processor/README.md](Processor/README.md).

The check cashing app in its own window, with the MagTek Excella
scanner. Owner's direction (2026-11-10/11): the scanner is the default,
like the counter programs cashiers know — the window opens on Cash a
check, Enter gets the scanner ready, and the moment a check goes in its
MICR line and pictures fill the page. Without the scanner the cashier
types the MICR line.

It is a thin window: every check, customer and picture is saved on
dinerobook.com the moment it is entered, so the back office and phones
see it live. Nothing is kept on the PC except the window's sign-in and
the computer's check cashing activation (its browser data).

## Parts

| Folder | What |
|---|---|
| `CheckDesk/` | The window (WinForms + Microsoft Edge WebView2) and the calls to MagTek's `MTXMLMCR.dll` (`MagTekLibrary`). 32-bit, because that library is. |
| `CheckDesk.Core/` | What the window does, without the window: the Excella (`ExcellaScanner` on `IMagTekLibrary`), the page's messages about the scanner (`ScannerBridge`), the computer's signature (`DeviceBridge`) and the program itself (`AppBridge`), which addresses the window may open (`NavigationPolicy`), what a second start does (`SecondStart`), `settings.json`, where MagTek's library is (`ScannerLibrary`), what the scanner's codes mean (`ExcellaCodes`), the log, a demo scanner. |
| `CheckDesk.Tests/` | xUnit tests for `CheckDesk.Core`. |

The page side is `frontend/src/lib/scanner.ts`,
`frontend/src/components/CheckScanBar.tsx` and check cashing's Settings →
Devices (`CheckCashingDevices.tsx`); the message contract is in
`api/Modules/CheckCashing/INVARIANTS.md` ("Scanner").

## Install (a store)

Sign in to the back office, Store settings → Money services → **Check
cashing app for Windows**, and download it there (or check cashing's
own page on a computer without the app). Both give the same file:
**<https://github.com/dinerobook/cambio-express/releases/download/check-desk/DineroBookCheckDesk-Setup.exe>**
(always the current version, the address never changes).

- One click, no administrator password: it installs for the Windows
  user who runs it (`%LOCALAPPDATA%\DineroBookCheckDesk`), puts
  **DineroBook Check Desk** on the desktop and in the Start menu, and
  installs Microsoft Edge WebView2 when the PC lacks it. Install it in
  the Windows account the cashiers use: the sign-in and the computer's
  activation belong to that account.
- It is not signed yet, so Windows SmartScreen may say "Windows
  protected your PC": **More info → Run anyway**.
- It updates itself (`Updater`): it looks at start and every 4 hours,
  downloads quietly, and the new version goes in the next time Check
  Desk is started, or at once with "Restart to update" in Settings →
  Devices. A window in use is never closed or changed by itself. Most
  changes need none of this: the pages come from dinerobook.com, so
  they are new the moment the site is. Only the window and the scanner
  are in the program.
- Remove it in Windows Settings → Apps. The sign-in, activation and log
  in `%LOCALAPPDATA%\DineroBook\CheckDesk` stay.

The program opens nothing by itself: the server answers only a store
with check cashing on, a signed-in user and that store's one activated
computer. The window holds that computer's key in its security chip
(`MachineKey`), where it cannot be copied, and signs what the server
asks (`DeviceBridge`). A store moves to another computer once in 30
days (`api/Modules/CheckCashing/INVARIANTS.md` "One computer"). The key
belongs to the Windows account and survives an update or a reinstall;
resetting Windows or clearing the TPM makes it a new computer.

### The scanner

1. MagTek's Excella USB driver and API (`MTXMLMCR.dll`) must be on the
   PC; they are when MagTek's demo program is. The library is looked for
   in any `MagTek` folder under Program Files (`ScannerLibrary`), then
   where Windows looks. Anywhere else goes in `scannerLibrary` below.
2. Only one program can hold the scanner: close the old check program.
3. **Settings → Devices** in the app shows the scanner's model and
   serial number, or what is wrong and what to do. For us there is more
   in **Scanner check…** ($ icon at the top left of the window, or
   Alt+Space): the version, the library, every connection tried and what
   it said, with a Copy button.

How the scanner is found and used (`ExcellaScanner`, checked against
MagTek's manual 99875340):

- Every connection in MagTek's list (`micrdev.ini`) is tried, USB names
  first, then `192.168.10.100`, where a USB Excella answers out of the
  box. One counts only when the scanner answers on it.
- MagTek's library can wait for a scanner without an end, so every call
  is made on one thread of its own and nothing waits for it for long: a
  look answers "still looking" after 4 seconds, and a closed window ends
  the program after 4 seconds whatever that thread does (`Program.End`).
  Never call the library from another thread, and never wait for it
  without a limit: 1.0.0 did, and stayed running unseen after its window
  was closed, so the icon opened nothing.
- A scan asks for a check in waits of 8 seconds, for up to a minute.
  "Scan" again right after "Stop" takes over the wait that is going on,
  so a check put in at once is not lost.
- A page that did not load because the internet is out is tried again
  every 10 seconds.
- The icon always opens something: a second start brings the open window
  to the front, and ends one that is stuck without a window
  (`SecondStart`).

`app.log` in `%LOCALAPPDATA%\DineroBook\CheckDesk` keeps the same facts
and the scanner's own code for each scan that failed. Never what is on a
check.

Optional `settings.json` in the same folder:

```json
{ "home": "https://dinerobook.com/app/check-cashing", "docFeed": "MANUAL", "demoScanner": false, "scannerLibrary": "C:\\Tools\\MTXMLMCR.dll" }
```

`docFeed` is `MANUAL` (one check in the slot) or `AUTOFEED`;
`demoScanner` (or `--demo-scanner`) pretends to read a sample check, to
try the window without a scanner; `--stuck-scanner` pretends to be a
scanner that never answers, for the install test. `home` must be https (or a local test
server).

### Old program layout

**Old program layout…** in the same menu is the first step of moving a
store from Emaginet (EmagineNET QuickCheck), whose records are in a
Microsoft Access file. A person picks that file; the window shows a
report of its tables, columns and what the values look like, and they
copy or save it to send to us. It is how we learn the layout without
anyone sending a store's customers.

- **Never a value** (`ColumnShape`, `FolderShape`): "9 digits", not the
  number; the years of dates, not a date; how many different codes, not
  the codes; kinds of files, not their names. An error's own words stay
  out too: they can quote a value.
- **Never the original** (`CopyOfFile`): it is read once, to copy it.
  Only the copy is opened, and it is deleted when the look ends (or at
  the next one, if the program was stopped). A table that points at
  another file is named, not opened.
- **Nothing is sent**, and a file with a password is left alone: no
  password is guessed and no lock is worked around.
- Read through Windows' own Jet engine (`AccessData`), 32-bit like this
  program. The install test makes a real Access file and checks all of
  the above on it (`--old-program <file> --report <file>`).

### The logo

`static/check-desk-logo.svg` is the mark (the sign-in shows it too).
`CheckDesk/app.ico` is made from it at 40, 48, 64, 128 and 256 pixels,
and from `CheckDesk/logo-small.svg`, the same check with only the tick,
at 16, 20, 24 and 32, where the lines would blur. Change both and build
the icon again when the mark changes. It is not the back office's green
`$` on purpose (owner, 2026-12-26): a PC can have both.

## Releasing

1. Raise `<Version>` in `CheckDesk/CheckDesk.csproj` in the pull
   request. Without it a merge releases nothing.
2. `.github/workflows/check-desk.yml` tests, packs the installer
   (Velopack) and, on a Windows machine, really installs it, opens it,
   closes and opens it with a scanner that never answers, updates it and
   removes it, and looks at a sample old database
   (`install-test.ps1`). The installer and
   pictures of the window are on the run's page (Artifacts).
3. On `main` it uploads the new version to the one `check-desk`
   release. Older `.nupkg` files stay there; to take a bad version back,
   release the old code with a higher number.

Every installed window reads that address (`Updater.Feed`). Moving it
(or making the repository private) needs a version that knows the new
place, released at the old one first, or installed windows stop
updating.

By hand, with the .NET 8 SDK:

```powershell
dotnet test desktop/windows/CheckDesk.Tests/CheckDesk.Tests.csproj
dotnet publish desktop/windows/CheckDesk/CheckDesk.csproj -c Release -r win-x86 --self-contained true -o publish
```

## Not yet

- Signing. Either Azure Artifact Signing (about $10 a month; `vpk pack
  --azureTrustedSignFile`) or the Microsoft Store (free, no warning at
  all, needs an MSIX package and a company developer account). A new
  certificate still shows the SmartScreen warning until enough people
  have installed the app.
- The scanner calls have not read a check on a real Excella yet.
- Scanning ID cards, and the phone as a backup scanner (QR code).
