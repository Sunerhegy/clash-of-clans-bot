# Clash of Clans Bot - installer (Windows)
# Needs the Bot Control Center (dashboard). If it is missing or outdated it is installed first:
#   1. from -DashboardQuelle <folder>, 2. from the sibling folder ..\Dashboard, 3. as a ZIP from GitHub.
# Installs the bot to <dashboard bots folder>\clash-of-clans with its own Python environment, asks for the
# MuMu instance, finds the game among the installed apps, asks for the villages and registers the bot.
#
#   Install.bat
#   Install.bat -DashboardQuelle D:\Downloads\Dashboard
param(
  [string]$DashboardQuelle = '',
  [switch]$OhneStart
)
$DashboardRepo = 'Sunerhegy/bot-control-center'
$ErrorActionPreference = 'Stop'
$Quelle = Split-Path -Parent $PSScriptRoot
$Home_ = if ($env:DASHBOARD_CONTROL_HOME) { $env:DASHBOARD_CONTROL_HOME } else { Join-Path $HOME '.bot-control-center' }
$MinDashboard = [version]'1.0.0'
$Spiel = 'clash-of-clans'

function Info($de, $en) { Write-Host "  $de" -ForegroundColor Cyan; Write-Host "  $en" -ForegroundColor DarkGray }
function Ok($de, $en)   { Write-Host "  OK  $de / $en" -ForegroundColor Green }
function Stopp($de, $en) {
  Write-Host ""; Write-Host "  FEHLER: $de" -ForegroundColor Red; Write-Host "  ERROR:  $en" -ForegroundColor Red; Write-Host ""
  exit 1
}

Write-Host ""
Write-Host "  =============================================" -ForegroundColor White
Write-Host "   Clash of Clans Bot  -  Installer" -ForegroundColor White
Write-Host "   By:Sunerhegy" -ForegroundColor Green
Write-Host "  =============================================" -ForegroundColor White
Write-Host ""

function PfadNeuLaden {
  $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}

# ---------------------------------------------------------------- 1. dashboard installed? otherwise install it first
$markerDatei = Join-Path $Home_ 'install.json'

function DashboardProblem {
  if (-not (Test-Path $markerDatei)) { return @('nicht installiert', 'not installed') }
  try { $m = Get-Content $markerDatei -Raw -Encoding UTF8 | ConvertFrom-Json } catch { return @('Installations-Marker defekt', 'install marker broken') }
  $app_ = $m.app_dir
  $pruef = @(
    (Join-Path $app_ 'shared\python\dashboard_link.py'),
    (Join-Path $app_ 'shared\python\kein_fenster.py'),
    (Join-Path $app_ 'dist\hub.cjs'),
    (Join-Path $app_ 'node_modules\electron\dist\electron.exe'),
    $m.config
  )
  if ($pruef | Where-Object { -not $_ -or -not (Test-Path $_) }) { return @('unvollständig', 'incomplete') }
  try { $v_ = [version]$m.version } catch { $v_ = [version]'0.0.0' }
  if ($v_ -lt $MinDashboard) { return @("veraltet ($v_)", "outdated ($v_)") }
  return $null
}

function DashboardInstallieren {
  $inst = $null; $tmp = $null
  $kand = @()
  if ($DashboardQuelle) { $kand += $DashboardQuelle }
  $kand += (Join-Path (Split-Path -Parent $Quelle) 'Dashboard')
  foreach ($k in $kand) {
    $f = Join-Path $k 'installer\install.ps1'
    if ((Test-Path $f) -and (Test-Path (Join-Path $k 'dashboard-core'))) { $inst = $f; break }
  }
  if ($inst) {
    Info "Installiere das Dashboard aus $(Split-Path -Parent (Split-Path -Parent $inst)) ..." "Installing the dashboard from $(Split-Path -Parent (Split-Path -Parent $inst)) ..."
  } else {
    $url = if ($env:BCC_DASHBOARD_ZIP) { $env:BCC_DASHBOARD_ZIP } else { "https://github.com/$DashboardRepo/archive/refs/heads/main.zip" }
    Info "Lade das Dashboard herunter ($url) ..." "Downloading the dashboard ($url) ..."
    $tmp = Join-Path $env:TEMP ('bcc-dashboard-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    $zip = Join-Path $tmp 'dashboard.zip'
    try {
      if (Test-Path $url) { Copy-Item $url $zip }
      else {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
      }
      Expand-Archive -Path $zip -DestinationPath $tmp -Force
    } catch {
      Stopp "Das Dashboard konnte nicht geladen werden ($url). Lade das Dashboard-Repo selbst herunter, entpacke es neben diesen Ordner (Name: Dashboard) und starte den Installer erneut." `
            "The dashboard could not be downloaded ($url). Download the dashboard repo yourself, unzip it next to this folder (name: Dashboard) and run the installer again."
    }
    $f = Get-ChildItem -Path $tmp -Recurse -Filter 'install.ps1' |
      Where-Object { $_.Directory.Name -eq 'installer' -and (Test-Path (Join-Path $_.Directory.Parent.FullName 'dashboard-core')) } |
      Select-Object -First 1
    if (-not $f) { Stopp 'Im heruntergeladenen Paket ist kein Dashboard-Installer.' 'The downloaded package contains no dashboard installer.' }
    $inst = $f.FullName
  }
  & powershell -NoProfile -ExecutionPolicy Bypass -File $inst -OhneStart
  $rc = $LASTEXITCODE
  if ($tmp) { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
  if ($rc -ne 0) { Stopp 'Die Dashboard-Installation ist fehlgeschlagen (Meldungen oben).' 'The dashboard installation failed (see messages above).' }
}

$problem = DashboardProblem
if ($problem) {
  Info "Bot Control Center (Dashboard): $($problem[0]) - wird jetzt zuerst installiert." "Bot Control Center (dashboard): $($problem[1]) - installing it first."
  Write-Host ""
  DashboardInstallieren
  Write-Host ""
  $problem = DashboardProblem
  if ($problem) { Stopp "Dashboard nach der Installation: $($problem[0])." "Dashboard after installing: $($problem[1])." }
}
$marker = Get-Content $markerDatei -Raw -Encoding UTF8 | ConvertFrom-Json
$app = $marker.app_dir
$dv = [version]$marker.version
$cfg = Get-Content $marker.config -Raw -Encoding UTF8 | ConvertFrom-Json
$Ziel = Join-Path $cfg.bots_path $Spiel
Ok "Bot Control Center $dv gefunden ($app)" "Bot Control Center $dv found ($app)"

# ---------------------------------------------------------------- 2. MuMu Player (dashboard setting, else search all drives, else ask)
function MumuOk($p) { $p -and ((Test-Path (Join-Path $p 'nx_main\MuMuManager.exe')) -or (Test-Path (Join-Path $p 'shell\MuMuManager.exe'))) }
$mumu = $cfg.mumu_path
if (-not (MumuOk $mumu)) {
  $mumu = $null
  foreach ($lw in (Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Root -match '^[A-Z]:\\$' })) {
    foreach ($pf in 'Program Files', 'Program Files (x86)') {
      $basis = Join-Path $lw.Root "$pf\Netease"
      if (-not (Test-Path $basis)) { continue }
      $treffer = Get-ChildItem $basis -Directory -Filter 'MuMuPlayer*' -ErrorAction SilentlyContinue |
        Where-Object { MumuOk $_.FullName } | Select-Object -First 1
      if ($treffer) { $mumu = $treffer.FullName; break }
    }
    if ($mumu) { break }
  }
}
if ($mumu -and -not (MumuOk $cfg.mumu_path)) {      # fix a wrong MuMu folder in the dashboard settings
  try {
    $cfg | Add-Member -NotePropertyName mumu_path -NotePropertyValue $mumu -Force
    [IO.File]::WriteAllText($marker.config, ($cfg | ConvertTo-Json -Depth 20), (New-Object Text.UTF8Encoding($false)))
    Ok "MuMu-Ordner im Dashboard eingetragen: $mumu" "MuMu folder saved in the dashboard: $mumu"
  } catch { }
}
while (-not $mumu) {
  Write-Host "  MuMu Player nicht gefunden. Ordner eingeben (darin liegt nx_main oder shell), leer = später." -ForegroundColor Yellow
  Write-Host "  MuMu Player not found. Enter its folder (contains nx_main or shell), empty = later." -ForegroundColor DarkYellow
  $eingabe = (Read-Host '  ').Trim('"', ' ')
  if (-not $eingabe) { $mumu = ''; break }
  if (MumuOk $eingabe) { $mumu = $eingabe } else { Write-Host "  Dort ist kein MuMuManager.exe. / No MuMuManager.exe there." -ForegroundColor Red }
}
if ($mumu) {
  Ok "MuMu Player gefunden ($mumu)" "MuMu Player found ($mumu)"
} else {
  Write-Host "  Hinweis: Pfad später in config.local.json (emulator.mumu_path) eintragen." -ForegroundColor Yellow
  Write-Host "  Note: set emulator.mumu_path in config.local.json later." -ForegroundColor DarkYellow
}

# ---------------------------------------------------------------- 3. Python 3.11-3.13
$kandidaten = @(
  @{ exe = 'py'; args = @('-3.12') }, @{ exe = 'py'; args = @('-3.11') }, @{ exe = 'py'; args = @('-3.13') },
  @{ exe = 'python'; args = @() }
)
function PythonSuchen {
  foreach ($k in $kandidaten) {
    if (-not (Get-Command $k.exe -ErrorAction SilentlyContinue)) { continue }
    try {
      $a = $k.args + @('-c', "import sys; print('%d.%d' % sys.version_info[:2])")
      $v = @(& $k.exe @a 2>$null)[0]
      if ($LASTEXITCODE -eq 0 -and $v -and [version]$v -ge [version]'3.11' -and [version]$v -lt [version]'3.14') { $script:pyVersion = $v; return $k }
    } catch { }
  }
  return $null
}
$py = PythonSuchen
if (-not $py -and (Get-Command winget -ErrorAction SilentlyContinue)) {
  Write-Host "  Python 3.12 fehlt. Jetzt automatisch installieren (winget)? [J/n]" -ForegroundColor Yellow
  Write-Host "  Python 3.12 is missing. Install it automatically now (winget)? [Y/n]" -ForegroundColor DarkYellow
  $antwort = Read-Host '  '
  if ($antwort -notmatch '^(n|no|nein)$') {
    & winget install -e --id Python.Python.3.12 --silent --accept-source-agreements --accept-package-agreements
    PfadNeuLaden
    $py = PythonSuchen
  }
}
if (-not $py) {
  Stopp 'Python 3.11 bis 3.13 fehlt. Bitte Python 3.12 von https://www.python.org installieren (Haken bei "py launcher") und den Installer erneut starten.' `
        'Python 3.11 to 3.13 is missing. Please install Python 3.12 from https://www.python.org (tick "py launcher") and run the installer again.'
}
Ok "Python $pyVersion gefunden" "Python $pyVersion found"

# ---------------------------------------------------------------- 4. bot running?
$laeuft = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -and $_.CommandLine -like "*$Ziel*" }
if ($laeuft) {
  Stopp 'Der Bot läuft noch. Bitte im Dashboard stoppen und den Installer erneut starten.' `
        'The bot is still running. Please stop it in the dashboard and run the installer again.'
}

# ---------------------------------------------------------------- 5. copy files (runtime/ is merged, never purged: counters stay)
Info "Kopiere den Bot nach $Ziel ..." "Copying the bot to $Ziel ..."
New-Item -ItemType Directory -Force -Path $Ziel | Out-Null
foreach ($d in 'core', 'modules', 'tools', 'vorlagen', 'obsidian') {
  & robocopy (Join-Path $Quelle $d) (Join-Path $Ziel $d) /MIR /NFL /NDL /NJH /NJS /NP /XD __pycache__ | Out-Null
  if ($LASTEXITCODE -ge 8) { Stopp "Kopieren fehlgeschlagen ($d)." "Copy failed ($d)." }
}
& robocopy (Join-Path $Quelle 'runtime') (Join-Path $Ziel 'runtime') /E /NFL /NDL /NJH /NJS /NP /XD __pycache__ | Out-Null
if ($LASTEXITCODE -ge 8) { Stopp 'Kopieren fehlgeschlagen (runtime).' 'Copy failed (runtime).' }
New-Item -ItemType Directory -Force -Path (Join-Path $Ziel 'installer') | Out-Null
Copy-Item (Join-Path $PSScriptRoot 'setup_config.py') -Destination (Join-Path $Ziel 'installer') -Force
Copy-Item (Join-Path $Quelle 'main.py'), (Join-Path $Quelle 'publish.py'), (Join-Path $Quelle 'requirements.txt'), `
          (Join-Path $Quelle 'config.example.json'), (Join-Path $Quelle 'icon.svg') -Destination $Ziel -Force
Ok 'Dateien kopiert' 'Files copied'

# ---------------------------------------------------------------- 6. Python environment
$venvPy = Join-Path $Ziel '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) {
  Info 'Lege Python-Umgebung an ...' 'Creating Python environment ...'
  $a = $py.args + @('-m', 'venv', (Join-Path $Ziel '.venv'))
  & $py.exe @a
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPy)) { Stopp 'Python-Umgebung konnte nicht angelegt werden.' 'Python environment could not be created.' }
}
Info 'Installiere Python-Pakete (beim ersten Mal 2-5 Minuten) ...' 'Installing Python packages (2-5 minutes the first time) ...'
$ok = $false
foreach ($versuch in 1..3) {
  & $venvPy -B (Join-Path $PSScriptRoot 'pip_ipv4.py') install --disable-pip-version-check -q -r (Join-Path $Ziel 'requirements.txt')
  if ($LASTEXITCODE -eq 0) { $ok = $true; break }
  if ($versuch -lt 3) { Info "Neuer Versuch in 10 s ($versuch/3) ..." "Retrying in 10 s ($versuch/3) ..."; Start-Sleep 10 }
}
if (-not $ok) { Stopp 'pip install fehlgeschlagen (Internetverbindung?).' 'pip install failed (internet connection?).' }
& $venvPy -B -c "import numpy, cv2, yaml, rapidocr_onnxruntime; print('ok')" | Out-Null
if ($LASTEXITCODE -ne 0) { Stopp 'Python-Pakete fehlen nach der Installation.' 'Python packages missing after installation.' }
Ok 'Python-Pakete installiert' 'Python packages installed'

# ---------------------------------------------------------------- 7. villages, then register in the dashboard
$env:PYTHONIOENCODING = 'utf-8'
$env:DASHBOARD_CONFIG = $marker.config
Push-Location $Ziel
try {
  & $venvPy -B -u (Join-Path $Ziel 'installer\setup_config.py') --bot-dir $Ziel --mumu $mumu
  if ($LASTEXITCODE -ne 0) { Stopp 'Einrichtung der Dörfer fehlgeschlagen.' 'Village setup failed.' }
  Info 'Melde den Bot im Dashboard an ...' 'Registering the bot in the dashboard ...'
  & $venvPy -B -u main.py --publish
  if ($LASTEXITCODE -ne 0) { Stopp 'Anmeldung im Dashboard fehlgeschlagen (main.py --publish, Meldungen oben).' 'Registering in the dashboard failed (main.py --publish, see messages above).' }
} finally { Pop-Location }
Ok 'Clash of Clans erscheint jetzt im Dashboard' 'Clash of Clans now shows up in the dashboard'

# ---------------------------------------------------------------- 8. notes
Write-Host ""
Write-Host "  Fertig! / Done!" -ForegroundColor Green
$exe = Join-Path $app 'node_modules\electron\dist\electron.exe'
$offen = Get-CimInstance Win32_Process -Filter "Name='electron.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -and $_.CommandLine -like "*$app*" }
if (-not $OhneStart -and -not $offen -and (Test-Path $exe)) { Start-Process -FilePath $exe -ArgumentList "`"$app`"" -WorkingDirectory $app }
Write-Host ""
Write-Host "  Wichtig / Important:" -ForegroundColor Yellow
Write-Host "   - Beim ersten Start richtet der Bot alles selbst ein: MuMu-Instanz, Deutsch, Spiel aus dem Play Store." -ForegroundColor White
Write-Host "     Du meldest dich nur einmal mit Google an; jede Frage kommt mit Bild ins Dashboard." -ForegroundColor White
Write-Host "     On the first start the bot sets up the MuMu instance, German and the game from the Play Store." -ForegroundColor DarkGray
Write-Host "     You only sign in with Google once; every question shows up in the dashboard with a picture." -ForegroundColor DarkGray
Write-Host "   - Nichts startet von selbst: im Dashboard Kachel 'Clash of Clans' -> Dorf -> Start." -ForegroundColor White
Write-Host "     Nothing starts on its own: in the dashboard tile 'Clash of Clans' -> village -> Start." -ForegroundColor DarkGray
Write-Host "   - Erst testen, ohne dass der Bot tippt:" -ForegroundColor White
Write-Host "     Test first, without the bot tapping:" -ForegroundColor DarkGray
Write-Host "     cd `"$Ziel`"; .venv\Scripts\python.exe -B main.py --account village-1 --dry-run" -ForegroundColor White
Write-Host "   - MuMu-Ordner, App und Dörfer: $Ziel\config.local.json" -ForegroundColor White
Write-Host "     MuMu folder, app and villages: $Ziel\config.local.json" -ForegroundColor DarkGray
Write-Host ""
