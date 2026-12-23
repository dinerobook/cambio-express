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
| `CheckDesk/` | The window (WinForms + Microsoft Edge WebView2) and the Excella through MagTek's `MTXMLMCR.dll`. 32-bit, because that library is. |
| `CheckDesk.Core/` | What the window does, without the window: the page's scanner messages (`ScannerBridge`), the computer's signature (`DeviceBridge`), which addresses the window may open (`NavigationPolicy`), `settings.json`, where MagTek's library is (`ScannerLibrary`), what the scanner's codes mean (`ExcellaCodes`), the log, a demo scanner. |
| `CheckDesk.Tests/` | xUnit tests for `CheckDesk.Core`. |

The page side is `frontend/src/lib/scanner.ts` and
`frontend/src/components/CheckScanBar.tsx`; the message contract is in
`api/Modules/CheckCashing/INVARIANTS.md` ("Scanner").

## Install (a store)

Download and run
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
  Desk is started. A window in use is never closed or changed.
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
3. Click the $ icon at the top left of the window (or Alt+Space) →
   **Scanner check…**: the version, the library found and whether the
   scanner answers, with a Copy button.

`app.log` in `%LOCALAPPDATA%\DineroBook\CheckDesk` keeps the same facts
and the scanner's own code for each scan that failed. Never what is on a
check.

Optional `settings.json` in the same folder:

```json
{ "home": "https://dinerobook.com/app/check-cashing", "docFeed": "MANUAL", "demoScanner": false, "scannerLibrary": "C:\\Tools\\MTXMLMCR.dll" }
```

`docFeed` is `MANUAL` (one check in the slot) or `AUTOFEED`;
`demoScanner` (or `--demo-scanner`) pretends to read a sample check, to
try the window without a scanner. `home` must be https (or a local test
server).

## Releasing

1. Raise `<Version>` in `CheckDesk/CheckDesk.csproj` in the pull
   request. Without it a merge releases nothing.
2. `.github/workflows/check-desk.yml` tests, packs the installer
   (Velopack) and, on a Windows machine, really installs it, opens it,
   updates it and removes it (`install-test.ps1`). The installer and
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
- The scanner calls have not run on a real Excella yet.
- Scanning ID cards, and the phone as a backup scanner (QR code).
