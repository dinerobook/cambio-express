# Installs Check Desk on this Windows machine the way a store does,
# lets it update itself to a pretend newer version, and removes it.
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

$window.CloseMainWindow() | Out-Null
Wait-For 'closed' { -not (Get-Process DineroBookCheckDesk -ErrorAction SilentlyContinue) }
Open-App
Wait-Log 'start: version 99.0.0'
Start-Sleep 3
Save-Picture 'after-update'

# The computer's own key is the same one after an update.
$keys = @(Select-String -Path $log -Pattern ' key: ([0-9A-F]{12}) ' | ForEach-Object { $_.Matches[0].Groups[1].Value })
if ($keys.Count -ne 2 -or $keys[0] -ne $keys[1]) { throw "The computer's key did not stay: $keys" }
Write-Host 'OK: same key after the update'

Get-Process DineroBookCheckDesk | Stop-Process
Start-Process (Join-Path $app 'Update.exe') -ArgumentList 'uninstall', '--silent' -Wait
Wait-For 'removed' { -not (Test-Path $exe) }
Get-Content $log | Write-Host
