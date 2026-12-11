# Instalador do YouTube Automation System para Windows 10/11 (spec 016).
#
# Como rodar (PowerShell, dentro da pasta do projeto):
#   powershell -ExecutionPolicy Bypass -File scripts\instalar_windows.ps1
#
# O que faz, uma vez so: instala Git, uv (gerenciador de Python), FFmpeg, yt-dlp e
# Node.js pelo winget; instala o Python 3.14; cria a pasta .venv com o projeto; cria
# o .env; e mostra o que falta configurar. Pode rodar de novo sem medo.
# Texto sem acentos de proposito: o PowerShell 5 le scripts em outra codificacao.

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

function Write-Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }

function Update-SessionPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
}

function Install-IfMissing($command, $wingetId, $label) {
    if (Get-Command $command -ErrorAction SilentlyContinue) {
        Write-Host "  ok: $label ja instalado"
        return
    }
    Write-Host "  instalando $label ..."
    winget install --id $wingetId -e --silent --accept-package-agreements --accept-source-agreements | Out-Host
    Update-SessionPath
}

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    Write-Host "O winget nao foi encontrado. Instale o 'Instalador de Aplicativo' pela Microsoft Store e rode de novo." -ForegroundColor Red
    exit 1
}

Write-Step "1/5 Programas do sistema"
Install-IfMissing git 'Git.Git' 'Git'
Install-IfMissing uv 'astral-sh.uv' 'uv (Python)'
Install-IfMissing ffmpeg 'Gyan.FFmpeg' 'FFmpeg'
Install-IfMissing yt-dlp 'yt-dlp.yt-dlp' 'yt-dlp'
Install-IfMissing node 'OpenJS.NodeJS.LTS' 'Node.js'
Update-SessionPath

foreach ($tool in 'uv', 'ffmpeg', 'yt-dlp', 'node') {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        Write-Host "  $tool ainda nao aparece no PATH. Feche e abra o PowerShell e rode o instalador de novo." -ForegroundColor Yellow
        exit 1
    }
}

Write-Step "2/5 Python 3.14"
uv python install 3.14 | Out-Host

Write-Step "3/5 Ambiente do projeto (.venv)"
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    uv venv --python 3.14 .venv | Out-Host
}
uv pip install --python .venv\Scripts\python.exe -e ".[studio-ai]" | Out-Host

Write-Step "4/5 Arquivo .env"
if (-not (Test-Path '.env')) {
    Copy-Item '.env.example' '.env'
    Write-Host "  .env criado a partir do .env.example"
} else {
    Write-Host "  ok: .env ja existe (nada foi alterado)"
}

Write-Step "5/5 Conferencia"
& .venv\Scripts\python.exe -m src.interfaces.cli.main configurar

Write-Host "`nInstalacao concluida. Agora abra o Claude Code ou o Codex nesta pasta e diga: configurar" -ForegroundColor Green
