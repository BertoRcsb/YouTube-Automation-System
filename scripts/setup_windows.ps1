Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Push-Location $projectRoot
try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Docker was not found. Install Docker Desktop, restart PowerShell, and run this script again.'
    }

    docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        throw 'The Docker engine is not running. Start Docker Desktop, wait until it is ready, and rerun this script.'
    }

    if (-not (Test-Path '.env')) {
        Copy-Item -LiteralPath '.env.example' -Destination '.env'
        Write-Host 'Created .env from .env.example.'
    }
    else {
        Write-Host 'Kept existing .env unchanged.'
    }

    New-Item -ItemType Directory -Force -Path '.config/youtube-automation' | Out-Null

    docker compose config --quiet
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker Compose configuration validation failed.'
    }

    docker compose build api worker
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker image build failed. Check the Docker Desktop build output and rerun this script.'
    }

    docker compose up --detach --wait postgres redis
    if ($LASTEXITCODE -ne 0) {
        throw 'PostgreSQL or Redis did not become healthy. Check `docker compose logs postgres redis`.'
    }

    docker compose run --rm api alembic upgrade head
    if ($LASTEXITCODE -ne 0) {
        throw 'Database migration failed. Check the Docker output and rerun after resolving the reported issue.'
    }

    docker compose up --detach --wait
    if ($LASTEXITCODE -ne 0) {
        throw 'The API or worker did not become healthy. Check `docker compose ps` and `docker compose logs`.'
    }

    Write-Host ''
    Write-Host 'Setup complete. API docs: http://localhost:8000/docs'
    Write-Host 'Next: follow docs/WINDOWS_SETUP.md to authorize YouTube OAuth on this computer.'
}
finally {
    Pop-Location
}
