<#
  Nexus setup for Windows — double-click Nexus.bat, or run:

      powershell -ExecutionPolicy Bypass -File setup.ps1 [install|doctor|status|update|stop] [-Seed] [-NoBuild] [-Yes]

  On Windows, Nexus runs in Docker Desktop (the database it needs, PostgreSQL
  with pgvector, has no simple native Windows install). This script checks the
  machine, tells you exactly what to fix if something is missing, creates .env
  and config.yaml with generated secrets, starts the stack and opens it in your
  browser. Safe to re-run: existing .env and config.yaml are never overwritten.

  There is no database migration step — the app updates its own schema on start.
  For a production server use Linux and:  ./setup.sh --prod --hostname <fqdn>
#>
param(
  [Parameter(Position = 0)][ValidateSet('install', 'doctor', 'status', 'update', 'stop')][string]$Command = 'install',
  [switch]$Seed,
  [switch]$NoBuild,
  [switch]$Compliance,
  [switch]$Yes
)

$ErrorActionPreference = 'Stop'
# The frontend build tool sends no usage data.
$env:NEXT_TELEMETRY_DISABLED = '1'
Set-Location -LiteralPath $PSScriptRoot

# --- Output -----------------------------------------------------------------
$script:Fails = 0
function Log($m)  { Write-Host "[setup] $m" -ForegroundColor Cyan }
function Warn($m) { Write-Host "[setup] $m" -ForegroundColor Yellow }
function Ok($m)   { Write-Host "  + $m" -ForegroundColor Green }
function Note($m, $hint) { Write-Host "  ! $m" -ForegroundColor Yellow; if ($hint) { Write-Host "      $hint" } }
function Bad($m, $fix)   { Write-Host "  x $m" -ForegroundColor Red; if ($fix) { Write-Host "      fix: $fix" }; $script:Fails++ }
function Die($m, [string[]]$more) {
  Write-Host "[setup] $m" -ForegroundColor Red
  foreach ($l in $more) { Write-Host "        $l" }
  exit 1
}
function Interactive { -not $Yes -and [Environment]::UserInteractive }

# Run a native command quietly and report only whether it succeeded. Going
# through cmd keeps Windows PowerShell 5.1 from turning stderr into exceptions.
function Test-Native([string]$CommandLine) { cmd /c "$CommandLine >nul 2>&1"; return ($LASTEXITCODE -eq 0) }
function Have([string]$Name) { return [bool](Get-Command $Name -ErrorAction SilentlyContinue) }

# --- .env helpers (LF line endings, UTF-8 without BOM: Docker reads this file) ---
$EnvFile = Join-Path $PSScriptRoot '.env'
$Utf8 = New-Object System.Text.UTF8Encoding($false)
function Read-EnvLines { if (Test-Path $EnvFile) { return @([System.IO.File]::ReadAllText($EnvFile) -split "`r?`n") } return @() }
function Get-EnvValue([string]$Key) {
  foreach ($line in Read-EnvLines) { if ($line.StartsWith("$Key=")) { return $line.Substring($Key.Length + 1) } }
  return ''
}
function Set-EnvValue([string]$Key, [string]$Value) {
  $lines = New-Object System.Collections.Generic.List[string]
  $found = $false
  foreach ($line in Read-EnvLines) {
    if ($line.StartsWith("$Key=")) { $lines.Add("$Key=$Value"); $found = $true } else { $lines.Add($line) }
  }
  while ($lines.Count -gt 0 -and $lines[$lines.Count - 1] -eq '') { $lines.RemoveAt($lines.Count - 1) }
  if (-not $found) { $lines.Add("$Key=$Value") }
  [System.IO.File]::WriteAllText($EnvFile, (($lines -join "`n") + "`n"), $Utf8)
}
function New-RandomBytes([int]$Count) {
  $bytes = New-Object byte[] $Count
  $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  $rng.GetBytes($bytes); $rng.Dispose()
  return $bytes
}
function New-Hex([int]$Count) { return -join (New-RandomBytes $Count | ForEach-Object { $_.ToString('x2') }) }
function New-FernetKey { return [Convert]::ToBase64String((New-RandomBytes 32)).Replace('+', '-').Replace('/', '_') }

function Get-Port([string]$Key, [int]$Default) { $v = Get-EnvValue $Key; if ($v) { return [int]$v } return $Default }
function Test-PortInUse([int]$Port) {
  try { return [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue) }
  catch {
    $client = New-Object System.Net.Sockets.TcpClient
    try { $client.Connect('127.0.0.1', $Port); return $true } catch { return $false } finally { $client.Close() }
  }
}
function Test-StackExists { return [bool](cmd /c "docker compose ps -q 2>nul") }

$DockerDesktop = Join-Path $Env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'

# --- doctor: read-only checks, each with the fix for this machine -------------
function Invoke-Doctor {
  $script:Fails = 0
  Write-Host 'Checking this PC:'

  if (-not (Have 'docker')) {
    Bad 'Docker Desktop is not installed' 'winget install -e --id Docker.DockerDesktop   (then restart Windows and run this again)'
  }
  elseif (-not (Test-Native 'docker compose version')) {
    Bad 'Docker is installed but the "docker compose" command is missing' 'update Docker Desktop to a current version'
  }
  elseif (-not (Test-Native 'docker info')) {
    Bad 'Docker Desktop is installed but not running' 'start "Docker Desktop" from the Start menu and wait until it says "Engine running"'
    if (-not (Test-Native 'wsl --status')) {
      Note 'WSL 2, which Docker Desktop needs, does not look ready' 'in an Administrator PowerShell:  wsl --install   (then restart Windows)'
    }
  }
  else {
    $version = (cmd /c 'docker version --format "{{.Server.Version}}" 2>nul')
    Ok "Docker $version is running"
    $osType = (cmd /c 'docker info --format "{{.OSType}}" 2>nul')
    if ($osType -and $osType.Trim() -ne 'linux') {
      Bad 'Docker is set to Windows containers' 'right-click the Docker tray icon and choose "Switch to Linux containers..."'
    }
  }

  # Shell scripts checked out with Windows line endings fail inside Linux containers.
  $crlf = @()
  foreach ($f in @('backend\entrypoint.sh', 'docker\backup\entrypoint.sh', 'docker\backup\backup.sh', 'docker\backup\restore.sh', 'docker\caddy\Caddyfile')) {
    $path = Join-Path $PSScriptRoot $f
    if ((Test-Path $path) -and ([System.IO.File]::ReadAllText($path).Contains("`r`n"))) { $crlf += $f }
  }
  if ($crlf.Count -gt 0) {
    Note ("These files have Windows line endings, which breaks them inside containers: " + ($crlf -join ', ')) 'setup converts them for you (and .gitattributes keeps them right from now on)'
  }
  $script:CrlfFiles = $crlf

  if (-not (Test-StackExists)) {
    foreach ($spec in @(@('FRONTEND_PORT', 3000), @('BACKEND_PORT', 8000), @('POSTGRES_PORT', 5432), @('REDIS_PORT', 6379))) {
      $port = Get-Port $spec[0] $spec[1]
      if (Test-PortInUse $port) { Note "Port $port ($($spec[0])) is taken by another program" 'setup will pick a free port and record it in .env' }
    }
  }

  if (Test-Path $EnvFile) { Ok '.env exists' } else { Note '.env does not exist yet (setup creates it)' }
  if (Test-Path (Join-Path $PSScriptRoot 'config.yaml')) { Ok 'config.yaml exists' } else { Note 'config.yaml does not exist yet (setup creates it)' }

  $drive = Get-PSDrive -Name (Get-Item $PSScriptRoot).PSDrive.Name
  $freeGb = [math]::Floor($drive.Free / 1GB)
  if ($freeGb -lt 10) { Note "Only $freeGb GB free on this drive; the images need about 6 GB" } else { Ok "Disk space: $freeGb GB free" }

  $memGb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
  if ($memGb -lt 8) { Note "This PC has $memGb GB of memory; 8 GB or more is recommended" } else { Ok "Memory: $memGb GB" }

  Write-Host ''
  if ($script:Fails -eq 0) { Write-Host '  Ready.' }
  else { Write-Host "  $($script:Fails) problem(s) to fix first. Do the 'fix:' under each x, then run this again." }
}

# --- install ----------------------------------------------------------------
function Start-DockerIfInstalled {
  if ((Have 'docker') -and -not (Test-Native 'docker info') -and (Test-Path $DockerDesktop)) {
    Log 'Starting Docker Desktop (this can take a minute)...'
    Start-Process -FilePath $DockerDesktop | Out-Null
    foreach ($i in 1..90) { if (Test-Native 'docker info') { return }; Start-Sleep -Seconds 2 }
  }
}

function Invoke-Install {
  Start-DockerIfInstalled
  Invoke-Doctor
  if ($script:Fails -gt 0) { exit 1 }
  Write-Host ''

  foreach ($f in $script:CrlfFiles) {
    $path = Join-Path $PSScriptRoot $f
    [System.IO.File]::WriteAllText($path, [System.IO.File]::ReadAllText($path).Replace("`r`n", "`n"), $Utf8)
    Log "Converted $f to Unix line endings"
  }

  if (-not (Test-Path $EnvFile)) {
    $template = [System.IO.File]::ReadAllText((Join-Path $PSScriptRoot '.env.example')).Replace("`r`n", "`n")
    [System.IO.File]::WriteAllText($EnvFile, $template, $Utf8)
    Set-EnvValue 'POSTGRES_PASSWORD' (New-Hex 16)
    Log 'Created .env (with a generated database password)'
  }
  else { Log '.env already exists; leaving it untouched' }

  $config = Join-Path $PSScriptRoot 'config.yaml'
  if (-not (Test-Path $config)) {
    if ($Compliance) { Copy-Item (Join-Path $PSScriptRoot 'config.compliance.example.yaml') $config; Log 'Created config.yaml from config.compliance.example.yaml (strict compliance profile)' }
    else { Copy-Item (Join-Path $PSScriptRoot 'config.example.yaml') $config; Log 'Created config.yaml from config.example.yaml' }
  }
  else {
    Log 'config.yaml already exists; leaving it untouched'
    if ($Compliance) { Log '-Compliance only applies to a new config.yaml; to switch an existing one, set compliance.profile: strict in it' }
  }

  $session = Get-EnvValue 'SESSION_SECRET'
  if (-not $session -or $session -eq 'changeme_session_secret') { Set-EnvValue 'SESSION_SECRET' (New-Hex 32); Log 'Generated SESSION_SECRET' }
  if (-not (Get-EnvValue 'PRIVACY_PEPPER')) { Set-EnvValue 'PRIVACY_PEPPER' (New-Hex 32); Log 'Generated PRIVACY_PEPPER (used for pseudonyms in admin views)' }
  if (-not (Get-EnvValue 'ENCRYPTION_KEY') -and -not (Get-EnvValue 'ENCRYPTION_KEYS')) {
    Set-EnvValue 'ENCRYPTION_KEY' (New-FernetKey)
    Log 'Generated ENCRYPTION_KEY - back it up: it is needed to read stored source credentials'
  }
  Set-EnvValue 'NEXUS_MODE' 'docker'

  if (-not (Test-StackExists)) {
    foreach ($spec in @(@('FRONTEND_PORT', 3000), @('BACKEND_PORT', 8000), @('POSTGRES_PORT', 5432), @('REDIS_PORT', 6379))) {
      $port = Get-Port $spec[0] $spec[1]
      if (Test-PortInUse $port) {
        $try = $port + 1
        while (Test-PortInUse $try) { $try++ }
        Set-EnvValue $spec[0] "$try"
        Warn "Port $port is in use by another program - using $try for $($spec[0]) (saved in .env)"
      }
    }
  }

  if (-not $NoBuild) {
    Log 'Building images (the first build takes several minutes)...'
    docker compose build
    if ($LASTEXITCODE -ne 0) { Die 'The image build failed.' @('The messages above say why. A common cause is no internet access from Docker Desktop.') }
  }
  Log 'Starting Postgres, Redis, backend, frontend...'
  docker compose up -d
  if ($LASTEXITCODE -ne 0) { Die 'Docker could not start the stack.' @('The messages above say why.', 'Check everything with:  .\Nexus.bat doctor') }

  $backendPort = Get-Port 'BACKEND_PORT' 8000
  $frontendPort = Get-Port 'FRONTEND_PORT' 3000
  Log 'Waiting for the backend to become healthy...'
  $healthy = $false
  foreach ($i in 1..90) {
    try {
      $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 -Uri "http://localhost:$backendPort/api/health"
      if ($r.StatusCode -eq 200) { $healthy = $true; break }
    } catch { }
    Start-Sleep -Seconds 2
  }
  if (-not $healthy) { Die 'The backend did not become healthy in time.' @('Look at its log:  docker compose logs --tail=80 backend') }
  Log 'Backend is healthy.'

  if ($Seed) {
    Log 'Loading showcase demo data...'
    docker compose exec -T backend python -m scripts.seed_showcase_data
  }

  Write-Host ''
  Write-Host '  Nexus is up.'
  Write-Host ''
  Write-Host "    Open:  http://localhost:$frontendPort    and click ""Create Admin Account"""
  Write-Host ''
  Write-Host '  Next: choose your LLM provider under Settings -> LLM Providers.'
  Write-Host '  (A model running on this PC, e.g. Ollama, is reached from the containers at'
  Write-Host '   http://host.docker.internal:11434 rather than localhost.)'
  Write-Host ''
  Write-Host '    Stop:    .\Nexus.bat stop        Update:  .\Nexus.bat update'
  Write-Host '    Status:  .\Nexus.bat status      Check:   .\Nexus.bat doctor'
  Write-Host ''
  if (Interactive) { Start-Process "http://localhost:$frontendPort" }
}

function Invoke-Status {
  if (-not (Test-Native 'docker info')) { Die 'Docker Desktop is not running.' @('Start it from the Start menu.') }
  docker compose ps
  Write-Host ("URL: http://localhost:{0}" -f (Get-Port 'FRONTEND_PORT' 3000))
}

function Invoke-Stop {
  docker compose stop
  Log 'Stopped. Your data is kept; start again with:  .\Nexus.bat'
}

function Invoke-Update {
  if (-not ((Test-Path (Join-Path $PSScriptRoot '.git')) -and (Have 'git'))) {
    Warn 'Not a git checkout - re-applying setup with the files already here.'
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'setup.ps1') install -Yes
    exit $LASTEXITCODE
  }
  Log 'Checking for a newer version...'
  git fetch --quiet --tags
  if ($LASTEXITCODE -ne 0) { Die 'Could not reach the repository to check for updates.' @('Check the network connection and try again.') }
  $upstream = (cmd /c 'git rev-parse --abbrev-ref --symbolic-full-name @{u} 2>nul')
  if (-not $upstream) { Die 'This branch does not track a remote branch.' @('Set one with:  git branch --set-upstream-to=origin/main') }
  $behind = [int](git rev-list --count "HEAD..$upstream")
  $ahead = [int](git rev-list --count "$upstream..HEAD")
  if ($behind -eq 0) { Log 'Already up to date.'; return }

  Write-Host ''
  Write-Host "  $behind update(s) available:"
  git log --no-merges --format='    - %s' "HEAD..$upstream" | Select-Object -First 15 | ForEach-Object { Write-Host $_ }
  Write-Host ''
  if ($ahead -gt 0) {
    Die "This copy has $ahead commit(s) the repository does not, so it cannot be updated automatically." @('Nothing was changed. Push or set aside your commits first.')
  }

  # Snapshot settings (and the database when the stack is up) before touching anything.
  $dir = Join-Path $PSScriptRoot ('.nexus-setup\backups\' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  foreach ($f in @('.env', 'config.yaml')) { $src = Join-Path $PSScriptRoot $f; if (Test-Path $src) { Copy-Item $src (Join-Path $dir $f.TrimStart('.')) } }
  $before = (git rev-parse HEAD)
  if ((Test-Native 'docker info') -and (cmd /c 'docker compose ps -q postgres 2>nul')) {
    $user = Get-EnvValue 'POSTGRES_USER'; if (-not $user) { $user = 'ck_user' }
    $db = Get-EnvValue 'POSTGRES_DB'; if (-not $db) { $db = 'nexus' }
    cmd /c "docker compose exec -T postgres pg_dump -U $user -Fc $db > `"$dir\database.dump`" 2>nul"
  }
  Log "Snapshot saved to $dir"

  $stashed = $false
  if (cmd /c 'git status --porcelain --untracked-files=no 2>nul') {
    git stash push --quiet -m "nexus-update"
    $stashed = ($LASTEXITCODE -eq 0)
    if ($stashed) { Log 'Your local edits were set aside for the update.' }
  }
  git merge --ff-only --quiet $upstream
  if ($LASTEXITCODE -ne 0) {
    if ($stashed) { git stash pop --quiet }
    Die 'The update could not be applied; nothing was changed.' @('A file that is new in the update probably already exists here. Move it aside and retry.')
  }
  if ($stashed) {
    cmd /c 'git stash pop --quiet >nul 2>&1'
    if ($LASTEXITCODE -eq 0) { Log 'Your local edits were put back.' }
    else {
      git reset --quiet --hard HEAD
      Warn 'Your local edits overlap with the update, so they were NOT re-applied - they are saved, not lost.'
      Warn '  Re-apply with:  git stash pop   (then resolve the conflicts)'
    }
  }
  Write-Host "  To go back:  git reset --hard $($before.Substring(0, 7))  then run Nexus.bat"
  # Re-launch: this script itself may have changed.
  & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'setup.ps1') install -Yes
  exit $LASTEXITCODE
}

switch ($Command) {
  'doctor'  { Invoke-Doctor; if ($script:Fails -gt 0) { exit 1 } }
  'status'  { Invoke-Status }
  'stop'    { Invoke-Stop }
  'update'  { Invoke-Update }
  'install' { Invoke-Install }
}
