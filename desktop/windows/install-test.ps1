# Installs Check Desk on this Windows machine the way a store does,
# closes and opens it with a scanner that never answers, lets it update
# itself to a pretend newer version, and removes it.
# Run by .github/workflows/check-desk.yml; not for a store PC (it
# removes the installed app at the end).
param(
  [Parameter(Mandatory)] [string] $Setup,
  [Parameter(Mandatory)] [string] $Newer,
  [Parameter(Mandatory)] [string] $Pictures
)
$ErrorActionPreference = 'Stop'

$app = Join-Path $env:LOCALAPPDATA 'DineroBookCheckDesk'
$exe = Join-Path $app 'current\DineroBookCheckDesk.exe'
$log = Join-Path $env:LOCALAPPDATA 'DineroBook\CheckDesk\app.log'
$feed = (Resolve-Path $Newer).Path
$noFeed = Join-Path ([IO.Path]::GetTempPath()) 'check-desk-no-updates'
New-Item -ItemType Directory -Force $noFeed | Out-Null
New-Item -ItemType Directory -Force $Pictures | Out-Null

function Wait-For([string] $what, [scriptblock] $test, [int] $seconds = 90) {
  $until = (Get-Date).AddSeconds($seconds)
  while (-not (& $test)) {
    if ((Get-Date) -gt $until) {
      if (Test-Path $log) { Get-Content $log | Write-Host }
      Save-Picture 'timed-out'
      throw "Timed out: $what"
    }
    Start-Sleep -Milliseconds 500
  }
  Write-Host "OK: $what"
}
function Wait-Log([string] $text) {
  Wait-For "log says '$text'" { (Test-Path $log) -and (Select-String -Path $log -SimpleMatch $text -Quiet) }
}
function Open-App { Start-Process $exe -ArgumentList '--demo-scanner', '--update-from', "`"$feed`"" }
function Open-Stuck { Start-Process $exe -ArgumentList '--stuck-scanner', '--update-from', "`"$noFeed`"" }
function Close-App([int] $seconds = 90) {
  (Get-Process DineroBookCheckDesk).CloseMainWindow() | Out-Null
  Wait-For 'closed' { -not (Get-Process DineroBookCheckDesk -ErrorAction SilentlyContinue) } $seconds
}
function New-Log {
  Get-Content $log | Write-Host
  Remove-Item $log
}
function Save-Picture([string] $name) {
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  $area = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $picture = [System.Drawing.Bitmap]::new($area.Width, $area.Height)
  [System.Drawing.Graphics]::FromImage($picture).CopyFromScreen(0, 0, 0, 0, $picture.Size)
  $picture.Save((Join-Path (Resolve-Path $Pictures) "$name.png"))
}

Start-Process (Resolve-Path $Setup) -ArgumentList '--silent' -Wait
Wait-For 'installed' { Test-Path $exe }
Wait-For 'on the desktop' { Test-Path (Join-Path ([Environment]::GetFolderPath('Desktop')) 'DineroBook Check Desk.lnk') }

# MagTek's library can wait for a scanner without an end. The window
# must close all the same, and the icon must open it again.
foreach ($time in 1..2) {
  Open-Stuck
  Wait-Log 'page: opened'
  Close-App 15
  New-Log
}
# Setup over a window that is open, as a store does that sets it up
# once more.
Open-Stuck
Wait-Log 'page: opened'
Start-Process (Resolve-Path $Setup) -ArgumentList '--silent' -Wait
Wait-For 'set up again over an open window' {
  (Test-Path $exe) -and -not (Get-Process DineroBookCheckDesk -ErrorAction SilentlyContinue)
}
New-Log

# "Old program layout…" on a real Access database, made here by Windows'
# own (32-bit) Jet engine: the report tells the layout, holds no value,
# and leaves the file as it was and no copy behind.
$old = Join-Path ([IO.Path]::GetTempPath()) 'check-desk-old-program'
New-Item -ItemType Directory -Force $old | Out-Null
$make = Join-Path $old 'make.ps1'
@'
param([string] $File, [string] $Password)
$ErrorActionPreference = 'Stop'
$with = "Provider=Microsoft.Jet.OLEDB.4.0;Data Source=$File;"
if ($Password) { $with += "Jet OLEDB:Database Password=$Password;" }
(New-Object -ComObject ADOX.Catalog).Create($with) | Out-Null
$db = New-Object System.Data.OleDb.OleDbConnection $with
$db.Open()
function Run([string] $sql, [byte[]] $picture) {
  $command = $db.CreateCommand(); $command.CommandText = $sql
  if ($picture) { $command.Parameters.AddWithValue('p', $picture) | Out-Null }
  $command.ExecuteNonQuery() | Out-Null
}
Run 'CREATE TABLE Customer (ID INTEGER PRIMARY KEY, FullName TEXT(80), SSN TEXT(20), DOB DATETIME, Fee CURRENCY, Notes MEMO, Photo IMAGE)'
Run 'CREATE TABLE [Cashed Check] (ID COUNTER PRIMARY KEY, CustomerID INTEGER REFERENCES Customer (ID), Amount CURRENCY, IsBad BIT)'
Run "INSERT INTO Customer VALUES (41873, 'Marisol Quintanilla', '412-55-9083', #7/19/1983#, 1.75, 'owes a lot', ?)" ([byte[]](0xFF, 0xD8, 0xFF, 0xE0, 1, 2))
Run "INSERT INTO Customer VALUES (41874, 'Ed Smith', NULL, #2/3/1990#, 0, NULL, ?)" ([byte[]](0x91, 0x02, 0xAB, 7))
Run 'INSERT INTO [Cashed Check] (CustomerID, Amount, IsBad) VALUES (41873, 812.44, TRUE)'
$db.Close()
'@ | Set-Content $make
$shell32 = Join-Path $env:WINDIR 'SysWOW64\WindowsPowerShell\v1.0\powershell.exe'
function Get-Layout([string] $name, [string] $password) {
  $folder = Join-Path $old $name
  New-Item -ItemType Directory -Force $folder | Out-Null
  $file = Join-Path $folder 'check.mdb'
  & $shell32 -NoProfile -ExecutionPolicy Bypass -File $make -File $file -Password $password | Write-Host
  if ($LASTEXITCODE) { throw 'The sample database was not made' }
  $before = (Get-FileHash $file).Hash
  $report = Join-Path $old "$name.txt"
  Start-Process $exe -ArgumentList '--old-program', "`"$file`"", '--report', "`"$report`"" -Wait
  if ((Get-FileHash $file).Hash -ne $before) { throw 'The old database was changed' }
  if (Test-Path (Join-Path $env:LOCALAPPDATA 'DineroBook\CheckDesk\old-program-copy')) { throw 'A copy was left behind' }
  $text = Get-Content $report -Raw
  Write-Host $text
  $text
}
$layout = Get-Layout 'open' ''
foreach ($part in 'Tables: 2', '[Customer] 2 rows', '[Cashed Check] 1 rows', 'key: ID', '3 digits - 2 digits - 4 digits',
  'years 1983 to 1990', 'JPEG picture (50%), unknown, may be encrypted (50%)', 'yes or no',
  'Cashed Check.CustomerID -> Customer.ID') {
  if (-not $layout.Contains($part)) { throw "The layout report misses: $part" }
}
foreach ($value in 'Marisol', 'Quintanilla', 'Smith', '412', '9083', '41873', '812', 'owes') {
  if ($layout.Contains($value)) { throw "The layout report shows a value: $value" }
}
if (-not (Get-Layout 'locked' 'secret').Contains('locks its database with a password')) {
  throw 'A database with a password was not refused'
}
Write-Host 'OK: old program layout'

Open-App
Wait-Log 'page: opened'
Wait-Log 'update: 99.0.0 downloaded'
Wait-Log ' key: '
Start-Sleep 3
Save-Picture 'first-start'

# A second click while it is open must not close or update the window.
$window = Get-Process DineroBookCheckDesk
Open-App
Start-Sleep 5
if ($window.HasExited) { throw 'The open window was closed by a second start' }
if (Select-String -Path $log -SimpleMatch 'start: version 99.0.0' -Quiet) { throw 'Updated while in use' }

Close-App
Open-App
Wait-Log 'start: version 99.0.0'
Start-Sleep 3
Save-Picture 'after-update'

# The computer's own key is the same one after an update.
$keys = @(Select-String -Path $log -Pattern ' key: ([0-9A-F]{12}) ' | ForEach-Object { $_.Matches[0].Groups[1].Value })
if ($keys.Count -ne 2 -or $keys[0] -ne $keys[1]) { throw "The computer's key did not stay: $keys" }
Write-Host 'OK: same key after the update'

# "Old program layout…" opens from the title bar's menu.
Add-Type -Namespace Native -Name User32 -MemberDefinition '[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr window, uint message, IntPtr w, IntPtr l);'
[Native.User32]::PostMessage((Get-Process DineroBookCheckDesk).MainWindowHandle, 0x0112, [IntPtr] 0x20, [IntPtr]::Zero) | Out-Null
Start-Sleep 3
Save-Picture 'old-program'

Get-Process DineroBookCheckDesk | Stop-Process
Start-Process (Join-Path $app 'Update.exe') -ArgumentList 'uninstall', '--silent' -Wait
Wait-For 'removed' { -not (Test-Path $exe) }
Get-Content $log | Write-Host
