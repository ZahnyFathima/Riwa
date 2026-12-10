# Windows equivalent of the Makefile:  ./tasks.ps1 <env|up|down|migrate|seed|test|reset|demo|logs>
param([Parameter(Mandatory = $true)][string]$Task)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Invoke-Compose { docker compose @args; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } }

function New-EnvFile {
    if (-not (Test-Path .env)) {
        $bytes = New-Object byte[] 48
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $secret = [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_').TrimEnd('=')
        $lines = (Get-Content .env.example) -replace '^JWT_SECRET=.*', "JWT_SECRET=$secret"
        # UTF-8 without a byte-order mark (Windows PowerShell's -Encoding utf8 adds one, which breaks the first key).
        [System.IO.File]::WriteAllLines((Join-Path $PSScriptRoot ".env"), $lines, (New-Object System.Text.UTF8Encoding($false)))
        Write-Host ".env created"
    }
}

switch ($Task) {
    "env"     { New-EnvFile }
    "up"      { New-EnvFile; Invoke-Compose up -d --build }
    "down"    { Invoke-Compose down }
    "migrate" { Invoke-Compose run --rm api alembic upgrade head }
    "seed"    { Invoke-Compose run --rm api python -m scripts.seed }
    "test"    { Invoke-Compose run --rm api pytest -q }
    "reset"   {
        # reset deletes every table. On a shared database (e.g. Supabase) that wipes the whole team's data.
        $url = (Get-Content .env | Where-Object { $_ -match '^DATABASE_URL=' }) -replace '^DATABASE_URL=', ''
        if ($url -notmatch '@db:5432/') {
            Write-Host "DATABASE_URL is NOT the local Docker database. reset will DELETE ALL DATA in it." -ForegroundColor Red
            if ((Read-Host "Type WIPE to continue") -cne "WIPE") { Write-Host "Cancelled."; exit 1 }
        }
        Invoke-Compose run --rm api alembic downgrade base
        Invoke-Compose run --rm api alembic upgrade head
        Invoke-Compose run --rm api python -m scripts.seed
    }
    "demo"    { Invoke-Compose run --rm api python -m scripts.demo_flow }
    "logs"    { Invoke-Compose logs -f api }
    default   { Write-Error "Unknown task '$Task'. Use env|up|down|migrate|seed|test|reset|demo|logs" }
}
