param(
    [int]$TestUsers = 2,
    [string[]]$Users = @(),
    [switch]$SkipComposeUp,
    [switch]$ForceCert,
    [switch]$Rebuild
)

$ErrorActionPreference = "Stop"

function Ensure-Command {
    param([string]$Name)
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Command '$Name' is not available. Install it first."
    }
}

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$certDir = Join-Path $root "config/nginx/certs"
$certKey = Join-Path $certDir "server.key"
$certCrt = Join-Path $certDir "server.crt"
$envPath = Join-Path $root ".env"
$envExamplePath = Join-Path $root ".env.example"
$usersLocal = Join-Path $root "config/users/users.local.yaml"

Write-Host "Project root: $root"

Ensure-Command "docker"
docker info | Out-Null

if (-not (Test-Path $envPath)) {
    Write-Host "Bootstrapping .env from .env.example"
    Copy-Item $envExamplePath $envPath
}

# 1. Self-signed cert (if missing or forced)
New-Item -ItemType Directory -Force -Path $certDir | Out-Null
if ($ForceCert -or -not ((Test-Path $certKey) -and (Test-Path $certCrt))) {
    Write-Host "Generating self-signed certificate..."
    docker run --rm -v "${certDir}:/out" alpine:3.20 sh -lc `
      "apk add --no-cache openssl >/dev/null && openssl req -x509 -nodes -days 365 -newkey rsa:2048 -keyout /out/server.key -out /out/server.crt -subj '/CN=localhost'" `
      | Out-Null
} else {
    Write-Host "Certificate already exists. Use -ForceCert to regenerate."
}

# 2. Build the openclaw-tools image used by users.py / skill-gate / memory-indexer
Write-Host "Building openclaw-tools image..."
docker compose --project-directory $root build skill-gate | Out-Null

function Invoke-Users {
    param([Parameter(ValueFromRemainingArguments)] [string[]]$Args)
    $argString = ($Args | ForEach-Object { '"' + $_.Replace('"', '\"') + '"' }) -join " "
    & docker run --rm -v "${root}:/work" -w /work openclaw-tools:local `
        python /work/scripts/users.py $Args
    if ($LASTEXITCODE -ne 0) { throw "users.py failed with exit $LASTEXITCODE" }
}

# 3. Sync users registry. If users.local.yaml is missing AND no -Users specified,
#    seed N test users with deterministic passwords.
if ($Users.Count -gt 0) {
    Write-Host "Adding/updating users from -Users: $($Users -join ', ')"
    # Append to users.local.yaml — easiest path: write a small temp YAML, then sync.
    $entries = ($Users | ForEach-Object { "  - id: $_`n    password_source: test" }) -join "`n"
    if (-not (Test-Path $usersLocal)) {
        @"
version: 1
users:
"@ | Set-Content -Path $usersLocal -Encoding utf8
    }
    Add-Content -Path $usersLocal -Value $entries -Encoding utf8
    Invoke-Users sync
} elseif (-not (Test-Path $usersLocal)) {
    Write-Host "Seeding $TestUsers test user(s) (deterministic passwords)..."
    Invoke-Users seed-test --count $TestUsers
} else {
    Write-Host "Re-syncing existing users.local.yaml..."
    Invoke-Users sync
}

# 4. Squid mode
$mode = ($Env:SQUID_MODE)
if (-not $mode) { $mode = "open" }
Write-Host "Setting squid mode -> $mode"
docker run --rm -v "${root}:/work" -w /work openclaw-tools:local `
    python /work/scripts/squid_mode.py $mode | Out-Null

# 4b. Docker Desktop (Windows): Linux-nginx в контейнере не совпадает с ACL владельца файла на хосте —
# без чтения для «Everyone»/Users open() на htpasswd.crt/key даёт EACCES → 500.
if ($env:OS -eq "Windows_NT") {
    Write-Host "Adjusting ACLs on nginx secrets for container read access (Windows)..."
    $paths = @(
        (Join-Path $root "config/nginx/htpasswd"),
        (Join-Path $root "config/nginx/certs/server.crt"),
        (Join-Path $root "config/nginx/certs/server.key")
    )
    foreach ($p in $paths) {
        if (Test-Path $p) {
            icacls $p /grant "*S-1-1-0:(R)" | Out-Null
            icacls $p /grant "*S-1-5-32-545:(R)" | Out-Null
        }
    }
}

# 5. Compose up
if (-not $SkipComposeUp) {
    Push-Location $root
    try {
        if ($Rebuild) { docker compose build }
        docker compose up -d
        docker compose ps
        # Docker Desktop: bind-mounted workspace dirs часто root:root → процесс node не может писать (AGENTS.md и др.)
        Write-Host "Fixing workspace ownership in OpenClaw containers (uid 1000 = app user)..."
        docker ps --format "{{.Names}}" | Where-Object { $_ -match '^openclaw-(analyst|programmer|user[0-9]+)$' } | ForEach-Object {
            docker exec -u 0 $_ chown -R 1000:1000 /home/node/.openclaw/workspace /home/node/.openclaw/agents 2>$null
        }
    } finally {
        Pop-Location
    }
}

Write-Host ""
Write-Host "Done. Open https://localhost and sign in with one of the configured users."
Write-Host "If you used seed-test, run 'docker run --rm -v ${root}:/work -w /work openclaw-tools:local python /work/scripts/users.py list' to see them."
Write-Host "Watch the (non-headless) browser via VNC at http://localhost:7900"
